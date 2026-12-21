import json
from pathlib import Path
import tempfile
import unittest

from assistant.exporter import Exporter, ConversionError


class RectTests(unittest.TestCase):
    def test_esp_f_rectangle_uses_standard_xy_width_height_layer(self):
        raw = json.loads((Path(__file__).parent / 'fixtures/C19949062.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as temp:
            _, fp, *_ = Exporter(Path(temp)).parse('C19949062', raw)
        ox, oy = (float(raw['packageDetail']['dataStr']['head'][k]) for k in ('x', 'y'))
        x, y = round((3981.807-ox)*100000), round((oy-2966.375)*100000)
        w, h = 3740500, 5666500
        expected = {(x,y,x+w,y), (x+w,y,x+w,y-h), (x+w,y-h,x,y-h), (x,y-h,x,y)}
        self.assertTrue(expected.issubset({(t.x1,t.y1,t.x2,t.y2) for t in fp.tracks if t.layer == 33 and t.width == 100000}))
