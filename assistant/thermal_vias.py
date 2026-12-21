"""Represent vias enclosed by a numbered SMD pad as plated pads on its net."""

import math

from jlc2ad_core.types import LAYER_MAP, PAD_SHAPE_RECT, PAD_SHAPE_ROUND, Pad, UNIT_SCALE


def _pad_local(pad, x, y):
    angle = math.radians(pad.rotation)
    dx, dy = x - pad.x, y - pad.y
    return (dx * math.cos(angle) + dy * math.sin(angle),
            dy * math.cos(angle) - dx * math.sin(angle))


def thermal_via_pads(shapes, pads, origin_x, origin_y):
    converted = []
    for fields in shapes:
        try:
            # Standard VIA stores copper diameter and drill radius in 10 mil units.
            x, y, diameter = map(float, fields[1:4])
            drill = 2 * float(fields[5])
            if not all(map(math.isfinite, (x, y, diameter, drill))):
                raise ValueError
            x = round((x - origin_x) * UNIT_SCALE)
            y = round((origin_y - y) * UNIT_SCALE)
            size = round(diameter * UNIT_SCALE)
            hole = round(drill * UNIT_SCALE)
            if not 0 < hole < size <= 0x7fffffff or max(abs(x), abs(y)) > 0x7fffffff:
                raise ValueError
        except (ValueError, IndexError, OverflowError) as exc:
            raise ValueError('VIA 坐标或孔径无效，已阻止导出') from exc

        if fields[4].strip() or any(value.strip() for value in fields[8:]):
            raise ValueError('暂不支持带网络或扩展属性的 VIA，已阻止导出')

        radius = size / 2
        owners = []
        touching = []
        for pad in pads:
            px, py = _pad_local(pad, x, y)
            gap_x = max(abs(px) - pad.size_x / 2, 0)
            gap_y = max(abs(py) - pad.size_y / 2, 0)
            # Use the pad bounding box as a conservative overlap check.
            if math.hypot(gap_x, gap_y) <= radius:
                touching.append(pad)
            if (pad.shape == PAD_SHAPE_RECT and pad.layer in (1, 32) and not pad.hole_size
                    and abs(px) + radius <= pad.size_x / 2
                    and abs(py) + radius <= pad.size_y / 2):
                owners.append(pad)
        if len(owners) != 1 or touching != owners:
            raise ValueError('VIA 未完全落在唯一矩形贴片焊盘内，无法确认引脚编号')
        if any(math.hypot(x - via.x, y - via.y) < (hole + via.hole_size) / 2
               for via in converted):
            raise ValueError('VIA 钻孔重叠，已阻止导出')
        converted.append(Pad(x=x, y=y, size_x=size, size_y=size, hole_size=hole,
                             shape=PAD_SHAPE_ROUND, layer=LAYER_MAP[11],
                             name=owners[0].name, plated=True))
    return converted
