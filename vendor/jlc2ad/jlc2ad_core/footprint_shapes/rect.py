import math
from typing import List

from ..types import LAYER_MAP, Track
from .context import FootprintParseContext


class RectHandler:
    shape_type = 'RECT'

    def parse(self, parts, context: FootprintParseContext) -> List[Track]:
        x1, y1, w, h = map(float, parts[1:5])
        layer = LAYER_MAP[int(parts[5])]
        width = float(parts[8]) if len(parts) > 8 and parts[8] else 0.15
        if not all(math.isfinite(v) for v in (x1,y1,w,h,width)) or min(w,h,width) <= 0:
            raise ValueError('invalid RECT geometry')
        if len(parts) > 7 and parts[7] and float(parts[7]) % 360:
            raise ValueError('rotated RECT needs rotation conversion')
        if len(parts) > 9 and parts[9] not in ('', 'none'):
            raise ValueError('filled RECT needs filled region conversion')
        if layer not in (33,34,57,58,59,60,71):
            raise ValueError('RECT on functional layer needs filled region conversion')
        x2, y2 = x1 + w, y1 + h
        points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]
        return _tracks_from_points(points, width, layer, context)


def _tracks_from_points(points, width: float, layer: int, context: FootprintParseContext) -> List[Track]:
    tracks: List[Track] = []
    for index in range(len(points) - 1):
        x1, y1 = points[index]
        x2, y2 = points[index + 1]
        tracks.append(Track(
            x1=context.x(x1),
            y1=context.y(y1),
            x2=context.x(x2),
            y2=context.y(y2),
            width=context.size(width),
            layer=layer,
        ))
    return tracks


__all__ = ['RectHandler', '_tracks_from_points']
