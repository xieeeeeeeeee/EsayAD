"""Round non-plated mechanical holes in EasyEDA footprints."""
from dataclasses import dataclass
import math

from jlc2ad_core.types import LAYER_MAP, PAD_SHAPE_ROUND, Pad, UNIT_SCALE


@dataclass
class MountingHole(Pad):
    pass


def mounting_hole_pads(shapes, origin_x, origin_y):
    holes = []
    for fields in shapes:
        try:
            x, y, diameter = map(float, fields[1:4])
            if not all(map(math.isfinite, (x, y, diameter))):
                raise ValueError
            x = round((x - origin_x) * UNIT_SCALE)
            y = round((origin_y - y) * UNIT_SCALE)
            size = round(diameter * UNIT_SCALE)
            if not 0 < size <= 0x7fffffff or max(abs(x), abs(y)) > 0x7fffffff:
                raise ValueError
            if len(fields) < 5 or any(value.strip() for value in fields[6:]):
                raise ValueError
        except (ValueError, IndexError, OverflowError) as exc:
            raise ValueError('HOLE 坐标、直径或扩展属性无效，已阻止导出') from exc
        # AD's native NPTH representation: copper dimensions equal the hole,
        # no plating and no electrical designator. No annular copper remains.
        holes.append(MountingHole(x=x, y=y, size_x=size, size_y=size,
                                  hole_size=size, shape=PAD_SHAPE_ROUND,
                                  layer=LAYER_MAP[11], name='', plated=False))
    return holes
