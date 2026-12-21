"""Strict adapter around the pinned MIT converter; create new libraries only."""
import contextlib
import copy
from dataclasses import dataclass, replace
import io
import json
import math
import re
import struct
from pathlib import Path
import sys
import uuid

from .catalog import normalize_id, save_json
from .regions import flatten_region
from .pad_shapes import native_polygon

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(ROOT / 'vendor' / 'jlc2ad'))
from jlc2ad_core.footprint_parser import FootprintParser
from jlc2ad_core.schematic_parser import SchematicParser
from jlc2ad_core.sch_writer import SchLibWriter
from jlc2ad_core.writer_common import _safe_storage_name, _write_cstring_param_block
from jlc2ad_core.types import Region, LAYER_MAP
from .slots import SlottedPad, SlotPcbLibWriter, slot_geometry
from .thermal_vias import thermal_via_pads
from .mounting_holes import mounting_hole_pads


class ConversionError(RuntimeError):
    pass


class SourceWriter(SchLibWriter):
    def _write_pin_binary(self, pin):
        # EasyEDA's pin location is its wire connection point and its stroke
        # points into the body. Altium stores the body end and points outward.
        dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[pin.orientation]
        return super()._write_pin_binary(replace(
            pin, x=pin.x + dx*pin.length, y=pin.y + dy*pin.length,
            orientation=(pin.orientation + 2) % 4,
        ))

    def _build_component_data(self, sym, storage_name):
        original = super()._build_component_data(sym, storage_name)
        blocks, offset = [], 0
        while offset < len(original):
            header = struct.unpack_from('<I', original, offset)[0]
            size = header & 0xFFFFFF
            block = original[offset:offset+4+size]
            payload = block[4:]
            if header >> 24 or not any(payload.startswith(b'|RECORD='+kind+b'|') for kind in (b'45',b'46',b'48')):
                blocks.append(block)
            offset += 4+size
        for name, value in [('Source URL', sym.source_url), ('Library Source', 'JLCEDA/EasyEDA Official Library'),
                            ('JLCEDA', 'https://lceda.cn/'), ('EasyEDA', 'https://easyeda.com/')]:
            blocks.append(_write_cstring_param_block({'RECORD': '41', 'OwnerIndex': '0', 'OwnerPartId': '-1',
                                                'FontID': '2', 'IsHidden': 'T', 'Name': name, 'Text': value}))
        # A model must be owned by an implementation list (44), not by an
        # unrelated graphic/parameter. Both 46 and 48 belong to model 45.
        list_index = len(blocks)
        blocks.append(_write_cstring_param_block({'RECORD':'44', 'OwnerIndex':'0'}))
        model_index = len(blocks)
        blocks.append(_write_cstring_param_block({'RECORD':'45', 'OwnerIndex':str(list_index),
            'IndexInSheet':'-1', 'ModelName':sym.package, 'ModelType':'PCBLIB',
            'DatafileCount':'1', 'ModelDatafile0':sym.footprint_library,
            'ModelDatafileEntity0':sym.package, 'ModelDatafileKind0':'PCBLib',
            'IsCurrent':'T', 'IntegratedModel':'F', 'DatabaseModel':'F',
            'UniqueID':uuid.uuid4().hex[:8].upper()}))
        for kind in ('46','48'):
            blocks.append(_write_cstring_param_block({'RECORD':kind,'OwnerIndex':str(model_index)}))
        return b''.join(blocks)


@dataclass
class ExportResult:
    lcsc: str
    schlib: Path
    pcblib: Path
    manifest: Path
    symbol: object
    footprint: object
    pin_numbers: list[str]
    pad_numbers: list[str]
    warnings: list[str]


def normalize_component(lcsc: str, raw: dict) -> dict:
    sch = raw.get('dataStr')
    package = raw.get('packageDetail')
    if not isinstance(sch, dict) or not isinstance(package, dict) or not package.get('dataStr'):
        raise ConversionError('该元件没有完整的原理图符号与 PCB 封装')
    if not isinstance(package['dataStr'], dict):
        raise ConversionError('暂不支持该版本封装数据')
    if not isinstance(sch.get('shape'), list) or not isinstance(package['dataStr'].get('shape'), list):
        raise ConversionError('模型图元列表缺失')
    package = copy.deepcopy(package)
    for index, shape in enumerate(package['dataStr']['shape']):
        if shape.startswith('PAD~POLYGON~'):
            try:
                package['dataStr']['shape'][index] = '~'.join(native_polygon(shape.split('~')))
            except ValueError as exc:
                raise ConversionError(str(exc)) from exc
    sch = copy.deepcopy(sch)
    for index, shape in enumerate(sch['shape']):
        if not shape.startswith('P~'):
            continue
        sections = shape.split('^^')
        header = sections[0].split('~')
        if len(header) < 7:
            raise ConversionError('引脚头数据不完整')
        # The header carries the SPICE ordinal. Section 4 carries the physical
        # pin designator printed on the symbol and matched to footprint pads.
        if len(sections) > 4:
            number_fields = sections[4].split('~')
            if len(number_fields) > 4 and number_fields[4].strip():
                header[3] = number_fields[4].strip()
        if not header[6].strip():
            header[6] = '0'
        sections[0] = '~'.join(header)
        sch['shape'][index] = '^^'.join(sections)
    para = sch.get('head', {}).get('c_para', {})
    if sch.get('subparts') or sch.get('head', {}).get('subpart') or any(s.startswith('LIB~') for s in sch['shape']):
        raise ConversionError('初版暂不支持多单元符号')
    return {'lcsc_id': lcsc, 'title': raw.get('title') or lcsc, 'description': raw.get('description') or '',
            'sch_dataStr': sch, 'dataStr': package, 'package_name': package.get('title') or para.get('package') or lcsc,
            'designator': para.get('pre') or 'U?', 'value': para.get('Value') or '',
            'manufacturer': para.get('Manufacturer') or '',
            'manufacturer_part': para.get('Manufacturer Part') or raw.get('title') or lcsc,
            'supplier_part': lcsc, 'supplier': 'LCSC', 'attributes': para,
            'url': (raw.get('lcsc') or {}).get('url') or f'https://www.lcsc.com/search?q={lcsc}'}


def validate_shapes(data: dict) -> list[str]:
    warnings = []
    for scope, shapes, supported in [
        ('符号', data['sch_dataStr']['shape'], {'P', 'R', 'PL', 'PG', 'E', 'A', 'PT'}),
        ('封装', data['dataStr']['dataStr']['shape'], {'PAD', 'VIA', 'HOLE', 'TRACK', 'RECT', 'FILL', 'ARC', 'CIRCLE', 'POLY', 'SOLIDREGION'})]:
        for shape in shapes:
            fields = shape.split('~')
            kind = fields[0]
            if kind in {'T', 'TEXT', 'SVGNODE'}:
                warning = f'{scope}的文字/3D 图元未转换；需要在 AD 核对文字标记与极性'
                if warning not in warnings:
                    warnings.append(warning)
                continue
            if kind not in supported:
                raise ConversionError(f'暂不支持{scope}图元 {kind}，已阻止不完整导出')
            layer_field = {'PAD':6, 'TRACK':2, 'ARC':2, 'CIRCLE':5, 'RECT':5, 'SOLIDREGION':1, 'FILL':4, 'POLY':4}.get(kind) if scope == '封装' else None
            if layer_field is not None:
                try:
                    if int(fields[layer_field]) not in LAYER_MAP:
                        raise ValueError
                except (ValueError, IndexError) as exc:
                    raise ConversionError(f'封装 {kind} 图层无效或暂不支持') from exc
            if kind == 'SOLIDREGION':
                if len(fields) > 4 and fields[1] in {'99', '100', '101'} and fields[4] == 'cutout':
                    warnings.append('外观层的挖空未转换；不影响电气焊盘，需核对外观')
                    continue
                if len(fields) < 5 or fields[4] != 'solid' or int(fields[1]) not in LAYER_MAP:
                    raise ConversionError('暂不支持该区域或挖空类型')
                try:
                    flatten_region(fields[3])
                except ValueError as exc:
                    raise ConversionError(str(exc)) from exc
                if 'A' in fields[3]:
                    warning = '曲线区域已转换为闭合多边形，弧线离散误差不超过 0.001 mm（另有坐标取整）'
                    if warning not in warnings:
                        warnings.append(warning)
            if kind == 'PAD':
                if len(fields) < 16 or fields[1] not in {'RECT', 'ELLIPSE', 'OVAL'}:
                    raise ConversionError('初版暂不支持自定义多边形焊盘')
                try:
                    slot_geometry(fields)
                except ValueError as exc:
                    raise ConversionError(str(exc)) from exc
                if fields[6] not in ('1', '2', '11'):
                    raise ConversionError('暂不支持该焊盘层')
    return warnings


class Exporter:
    def __init__(self, output: Path):
        self.output = Path(output)

    def parse(self, lcsc: str, raw: dict):
        lcsc = normalize_id(lcsc)
        data = normalize_component(lcsc, raw)
        warnings = validate_shapes(data)
        if any(s.startswith('PAD~POLYGON~') for s in raw['packageDetail']['dataStr']['shape']):
            warnings.append('多边形轮廓已验证并还原为原生矩形或长圆焊盘，轮廓偏差不超过 0.001 mm（另有坐标取整）')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            symbol = SchematicParser().parse(data)
            footprint = FootprintParser().parse(data)
        pad_fields = [s.split('~') for s in data['dataStr']['dataStr']['shape'] if s.startswith('PAD~')]
        for i, (pad, fields) in enumerate(zip(footprint.pads, pad_fields)):
            try:
                expansions = [float(fields[index]) if len(fields) > index and fields[index].strip() else None
                              for index in (17, 18)]
                if any(v is not None and (not math.isfinite(v) or abs(v*100000) > 0x7fffffff) for v in expansions):
                    raise ValueError
            except ValueError as exc:
                raise ConversionError('焊盘钢网/阻焊扩展参数无效') from exc
            slot = slot_geometry(fields)
            if slot is not None:
                footprint.pads[i] = SlottedPad(**vars(pad), hole_length=slot[0], hole_rotation=slot[1])
                if slot[2] > 0.001:
                    warning = '槽孔源数据中心存在舍入差，转换误差不超过 0.002 mm'
                    if warning not in warnings:
                        warnings.append(warning)
            pad = footprint.pads[i]
            pad.paste_expansion, pad.solder_expansion = [round(v*100000) if v is not None else None for v in expansions]
        head = data['dataStr']['dataStr'].get('head', {})
        ox, oy = float(head.get('x', 0)), float(head.get('y', 0))
        for shape in data['dataStr']['dataStr']['shape']:
            fields = shape.split('~')
            if fields[0] == 'SOLIDREGION' and fields[4] == 'solid':
                vertices = flatten_region(fields[3])
                points = [(round((x - ox) * 100000), -round((y - oy) * 100000)) for x, y in vertices]
                if points[0] != points[-1]:
                    points.append(points[0])
                footprint.regions.append(Region(points=points, layer=LAYER_MAP[int(fields[1])]))
        if output.getvalue().strip():
            raise ConversionError(f'图元解析失败，已阻止导出：{output.getvalue().strip()}')
        if not symbol or not symbol.pins or not footprint.pads:
            raise ConversionError('符号没有引脚或封装没有焊盘')
        source_pins = [s.split('~')[3] for s in data['sch_dataStr']['shape'] if s.startswith('P~')]
        source_pads = [s.split('~')[8] for s in data['dataStr']['dataStr']['shape'] if s.startswith('PAD~')]
        if len(source_pins) != len(symbol.pins) or len(source_pads) != len(footprint.pads):
            raise ConversionError('转换后的引脚或焊盘数量与来源不一致')
        if set(source_pins) != set(source_pads):
            raise ConversionError(f'引脚与焊盘编号不匹配：{source_pins} / {source_pads}')
        if len(source_pins) != len(set(source_pins)):
            raise ConversionError('初版暂不支持重复编号/多单元符号')
        via_fields = [s.split('~') for s in data['dataStr']['dataStr']['shape'] if s.startswith('VIA~')]
        if via_fields:
            try:
                vias = thermal_via_pads(via_fields, footprint.pads, ox, oy)
            except ValueError as exc:
                raise ConversionError(str(exc)) from exc
            footprint.pads.extend(vias)
            warnings.append(f'保留 {len(vias)} 个焊盘内过孔，并沿用所在焊盘的编号')
        hole_fields = [s.split('~') for s in data['dataStr']['dataStr']['shape'] if s.startswith('HOLE~')]
        if hole_fields:
            try:
                holes = mounting_hole_pads(hole_fields, ox, oy)
            except ValueError as exc:
                raise ConversionError(str(exc)) from exc
            footprint.pads.extend(holes)
            warnings.append(f'保留 {len(holes)} 个非金属化安装孔（NPTH）')
        # Names are unique across parts and fit the Altium OLE 31-character storage limit.
        symbol.name = lcsc
        symbol.comment = data['manufacturer_part']
        footprint.name = lcsc + '_FP'
        footprint.model_3d = None
        symbol.package = footprint.name
        for obj in (symbol, footprint):
            for key in ('manufacturer', 'manufacturer_part', 'value', 'supplier_part', 'supplier'):
                setattr(obj, key, data[key])
        symbol.source_url = data['url']
        return symbol, footprint, sorted(source_pins), sorted(source_pads), warnings

    def export(self, lcsc: str, raw: dict) -> ExportResult:
        lcsc = normalize_id(lcsc)
        symbol, footprint, pins, pads, warnings = self.parse(lcsc, raw)
        folder = self.output / lcsc / uuid.uuid4().hex[:12]
        folder.mkdir(parents=True, exist_ok=False)
        schlib, pcblib = folder / f'{lcsc}.SchLib', folder / f'{lcsc}.PcbLib'
        symbol.footprint_library = str(pcblib.resolve())
        SourceWriter().write(str(schlib), [symbol])
        SlotPcbLibWriter().write(str(pcblib), [footprint])
        import olefile
        for file, name in ((schlib, symbol.name), (pcblib, footprint.name)):
            with olefile.OleFileIO(str(file)) as lib:
                if not lib.exists([name, 'Data']):
                    raise ConversionError('生成的库缺少元件数据流')
        manifest = folder / 'manifest.json'
        save_json(folder / 'source.json', raw)
        save_json(manifest, {'state': 'generated', 'lcsc': lcsc, 'symbol': symbol.name, 'footprint': footprint.name,
                            'pin_numbers': pins, 'pad_numbers': pads, 'warnings': warnings,
                            'schlib': str(schlib), 'pcblib': str(pcblib),
                            'source': '嘉立创EDA/EasyEDA官方库', 'source_url': symbol.source_url,
                            'converter': 'NatsumiAi/jlc2ad@7bb2d0f83790430d9aae892ecc2f67755c348b9d'})
        return ExportResult(lcsc, schlib, pcblib, manifest, symbol, footprint, pins, pads, warnings)
