"""Centered EasyEDA slots, written as native Altium pad size/shape records."""
from dataclasses import dataclass
import math
import struct

from jlc2ad_core.pcb_writer import PcbLibWriter, RecordPacker
from jlc2ad_core.types import Pad, UNIT_SCALE


@dataclass
class SlottedPad(Pad):
    hole_length: int = 0
    hole_rotation: float = 0.0


def slot_geometry(fields):
    """Return (total length, local CCW rotation, centre error in mm), or None for a round hole.

    EasyEDA's hole radius is half the drill width; endpoints are the centers
    of the two end caps. Altium's slot length is its full X dimension and its
    hole rotation is relative to the copper pad. Source Y points downwards.
    """
    try:
        length = float(fields[13].strip() or '0')
        if not math.isfinite(length) or length < 0:
            raise ValueError
        points = fields[14].strip()
        if not length and not points:
            # Native simple pads have a centered drill. Reject a separate
            # hole centre that cannot be represented by the native record.
            radius = float(fields[9] or '0')
            if not math.isfinite(radius) or radius < 0:
                raise ValueError('钻孔半径无效')
            if radius > 0 and len(fields) > 19 and fields[19].strip():
                cx, cy = map(float, fields[2:4])
                hx, hy = map(float, fields[19].split(','))
                if not all(math.isfinite(v) for v in (cx,cy,hx,hy)) or math.hypot(hx-cx,hy-cy) > 0.001 / 0.254:
                    raise ValueError('暂不支持偏心圆孔，已阻止导出')
            return None
        cx, cy, width, height = map(float, fields[2:6])
        radius = float(fields[9])
        rotation = float(fields[11] or '0')
        ends = [float(v) for v in points.split()]
        if len(ends) != 4 or not all(math.isfinite(v) for v in
                [cx, cy, width, height, radius, rotation, *ends]):
            raise ValueError
        diameter = 2 * radius
        x1, y1, x2, y2 = ends
        tolerance = 0.001 / 0.254  # 1 micrometre in source units.
        if fields[6] != '11' or width <= 0 or height <= 0 or diameter <= 0 or length <= diameter:
            raise ValueError
        if abs(math.hypot(x2-x1, y2-y1) + diameter - length) > tolerance:
            raise ValueError
        mx, my = (x1+x2)/2, (y1+y2)/2
        center_error = math.hypot(mx-cx, my-cy)
        # Some library records round the pad center to 2 decimal places.
        # Allow at most 2 micrometres only when the independent hole center
        # explicitly confirms the same slot axis; larger offsets remain unsafe.
        center_limit = tolerance
        if len(fields) > 19 and fields[19].strip():
            hx, hy = map(float, fields[19].split(','))
            if not all(math.isfinite(v) for v in (hx, hy)) or math.hypot(hx-mx, hy-my) > tolerance:
                raise ValueError('槽孔中心与端点不一致，已阻止导出')
            center_limit = 0.002 / 0.254
            center_error = max(center_error, math.hypot(hx-cx, hy-cy))
        if center_error > center_limit:
            raise ValueError('暂不支持偏心槽孔，已阻止导出')
        angle = (-math.degrees(math.atan2(y2-y1, x2-x1)) - rotation) % 180
        if math.isclose(angle, 180, abs_tol=1e-8):
            angle = 0.0
        return round(length * UNIT_SCALE), angle, center_error * 0.254
    except (ValueError, IndexError) as exc:
        raise ValueError(str(exc) if str(exc).startswith('暂不支持') else
                         '槽孔尺寸或端点数据不一致，已阻止导出') from exc


class SlotRecordPacker(RecordPacker):
    def pack_pad(self, pad):
        base = super().pack_pad(pad)
        # Subrecord 5 contains explicit mask expansions and modes.
        offset = 1
        for _ in range(4):
            offset += 4 + struct.unpack_from('<I', base, offset)[0]
        start = offset + 4
        body = bytearray(base)
        paste = getattr(pad, 'paste_expansion', None)
        solder = getattr(pad, 'solder_expansion', None)
        body[start + 101] = 0 if pad.hole_size else (2 if paste is not None else 1)
        body[start + 102] = 2 if solder is not None else 1
        if paste is not None:
            struct.pack_into('<i', body, start + 86, paste)
        if solder is not None:
            struct.pack_into('<i', body, start + 90, solder)
        base = bytes(body)
        if not isinstance(pad, SlottedPad):
            return base
        # Native 596-byte size/shape block (Altium PCB 6 binary format).
        # The first 29 layers and per-layer shape arrays repeat the simple pad.
        extra = bytearray(596)
        for i in range(29):
            struct.pack_into('<i', extra, 4*i, pad.size_x)
            struct.pack_into('<i', extra, 116+4*i, pad.size_y)
            extra[232+i] = pad.shape
        extra[262] = 2  # eSlotHole
        struct.pack_into('<i', extra, 263, pad.hole_length)
        struct.pack_into('<d', extra, 267, pad.hole_rotation)
        extra[532:564] = bytes([pad.shape]) * 32
        return base[:-4] + struct.pack('<I', len(extra)) + extra


class SlotPcbLibWriter(PcbLibWriter):
    def __init__(self):
        self.packer = SlotRecordPacker()
