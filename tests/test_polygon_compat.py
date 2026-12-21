import copy
import json
import unittest
import tempfile
from assistant.exporter import Exporter
from pathlib import Path

from assistant.pad_shapes import native_polygon


class PolygonCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads((Path(__file__).parent / 'fixtures/C165948.json').read_text(encoding='utf-8-sig'))
        self.pads = [s.split('~') for s in self.raw['packageDetail']['dataStr']['shape'] if s.startswith('PAD~POLYGON~')]

    def test_type_c_has_four_rectangular_polygon_pads(self):
        self.assertEqual(len(self.pads), 4)
        for fields in self.pads:
            with self.subTest(pad=fields[8]):
                original = copy.deepcopy(fields)
                expected = fields.copy()
                expected[1] = 'RECT'
                self.assertEqual(native_polygon(fields), expected)
                self.assertEqual(fields, original)

    def test_type_c_exports_paired_libraries(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Exporter(Path(folder)).export('C165948', self.raw)
            self.assertTrue(result.schlib.is_file())
            self.assertTrue(result.pcblib.is_file())
            self.assertEqual(sorted(set(result.pin_numbers)), sorted(set(result.pad_numbers)))

    def test_incomplete_crossed_or_clipped_rectangle_is_rejected(self):
        fields = self.pads[0].copy()
        fields[2:6] = ['0', '0', '2', '4']
        fields[11] = '0'
        for points in [
            [(1,2), (1,-2), (-1,2), (-1,-2)],  # crossed
            [(1,2), (1,-2), (-1,-1), (-1,2)],  # clipped corner
            [(1,2), (1,-2), (0,-2), (0,1), (-1,1), (-1,2)],  # notch
            [(1,2), (1,-2), (-1,-2), (-1,2)] * 2, # duplicate winding
            [(1,2), (1,-2), (-1,-2), (-1,2),(0.0,0.0)], # interior vertex
        ]:
            with self.subTest(points=points):
                fields[10] = ' '.join(str(v) for pt in points for v in pt)
                with self.assertRaises(ValueError):
                    native_polygon(fields)

    def test_rectangle_edges_must_fit_tolerance_including_long_chords(self):
        fields = self.pads[0].copy()
        fields[2:6] = ['0','0','2','4']
        fields[10] = '1 1.99 1 -2 -1 -2 -1 2 0.99 2'
        with self.assertRaises(ValueError):
            native_polygon(fields)

    def test_verified_capsule_still_uses_oval(self):
        raw = json.loads((Path(__file__).parent / 'fixtures/C534876.json').read_text(encoding='utf-8-sig'))
        fields = next(s.split('~') for s in raw['packageDetail']['dataStr']['shape'] if s.startswith('PAD~POLYGON~'))
        self.assertEqual(native_polygon(fields)[1], 'OVAL')

    def test_irregular_ams1117_outline_is_not_simplified_to_inaccurate_pad(self):
        raw = json.loads((Path(__file__).parent / 'fixtures/C351450.json').read_text(encoding='utf-8-sig'))
        fields = next(s.split('~') for s in raw['packageDetail']['dataStr']['shape'] if s.startswith('PAD~POLYGON~'))
        with self.assertRaises(ValueError):
            native_polygon(fields)

    def test_non_surface_or_hole_remains_rejected(self):
        for layer,hole in [('11','0'),('1','0.2')]:
            fields = self.pads[0].copy(); fields[6],fields[9] = layer,hole
            with self.assertRaises(ValueError):
                native_polygon(fields)


if __name__ == '__main__':
    unittest.main()
