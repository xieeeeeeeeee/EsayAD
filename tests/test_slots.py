import copy
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

import olefile

from assistant.exporter import ConversionError, Exporter


class SlotTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads((Path(__file__).parent / 'fixtures/C98732.json').read_text(encoding='utf-8'))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.exporter = Exporter(Path(self.temp.name))

    def test_offset_round_drill_is_rejected(self):
        shapes = self.raw['packageDetail']['dataStr']['shape']
        index = next(i for i,s in enumerate(shapes) if s.startswith('PAD~') and s.split('~')[8] == '1')
        fields = shapes[index].split('~')
        fields.extend([''] * max(0,20-len(fields)))
        fields[19] = f'{float(fields[2])+1},{fields[3]}'
        shapes[index] = '~'.join(fields)
        with self.assertRaisesRegex(ConversionError, '偏心圆孔'):
            self.exporter.export('C98732', self.raw)

    def test_xt60_exports_real_slots_and_preserves_round_power_holes(self):
        original = copy.deepcopy(self.raw)
        try:
            result = self.exporter.export('C98732', self.raw)
        except ConversionError as exc:
            self.fail(f'XT60 slot conversion rejected: {exc}')
        self.assertEqual(result.pin_numbers, ['1', '2', '3', '4'])
        self.assertEqual(result.pad_numbers, ['1', '2', '3', '4'])
        self.assertEqual(self.raw, original)
        with olefile.OleFileIO(str(result.pcblib)) as lib:
            blob = lib.openstream(['C98732_FP', 'Data']).read()
        # Independently walk six length-prefixed subrecords per pad.
        offset = 4 + struct.unpack_from('<I', blob, 0)[0]
        found = {}
        for _ in range(4):
            self.assertEqual(blob[offset], 2)
            offset += 1
            blocks = []
            for _ in range(6):
                size = struct.unpack_from('<I', blob, offset)[0]
                offset += 4
                blocks.append(blob[offset:offset + size])
                offset += size
            number = blocks[0][1:].decode('ascii')
            main, extra = blocks[4:]
            diameter = struct.unpack_from('<i', main, 45)[0]
            found[number] = (main, extra)
            if number in ('3', '4'):
                self.assertEqual(len(extra), 596)
                self.assertEqual(extra[262], 2)  # Native AD slot hole.
                self.assertAlmostEqual(diameter * 0.00000254, 0.8, places=4)
                length = struct.unpack_from('<i', extra, 263)[0]
                rotation = struct.unpack_from('<d', extra, 267)[0]
                self.assertAlmostEqual(length * 0.00000254, 1.9, places=4)
                pad_angle = struct.unpack_from('<d', main, 52)[0]
                self.assertAlmostEqual((rotation + pad_angle) % 180, 0, places=4)
            else:
                self.assertEqual(extra, b'')
                self.assertAlmostEqual(diameter * 0.00000254, 2.9, places=4)
        self.assertEqual(set(found), {'1', '2', '3', '4'})

    def test_slot_rotation_comes_from_endpoints_not_copper_orientation(self):
        shapes = self.raw['packageDetail']['dataStr']['shape']
        index = next(i for i, s in enumerate(shapes) if s.startswith('PAD~OVAL~'))
        fields = shapes[index].split('~')
        cx, cy = map(float, fields[2:4])
        half = (float(fields[13]) - 2 * float(fields[9])) / 2
        # A diagonal slot with a separately rotated copper pad.
        dx, dy = half / math.sqrt(2), -half / math.sqrt(2)
        fields[11] = '30'
        fields[14] = f'{cx-dx} {cy-dy} {cx+dx} {cy+dy}'
        shapes[index] = '~'.join(fields)
        try:
            _, footprint, *_ = self.exporter.parse('C98732', self.raw)
        except ConversionError as exc:
            self.fail(str(exc))
        self.assertAlmostEqual(footprint.pads[0].hole_rotation, 15, places=5)

    def test_unplated_slot_and_preview_preserve_the_hole(self):
        from assistant.app import App
        shapes = self.raw['packageDetail']['dataStr']['shape']
        index = next(i for i, s in enumerate(shapes) if s.startswith('PAD~OVAL~'))
        fields = shapes[index].split('~')
        fields[15] = 'N'
        shapes[index] = '~'.join(fields)
        result = self.exporter.export('C98732', self.raw)
        self.assertFalse(result.footprint.pads[0].plated)
        # Exercise the production preview path without a display/Tk event loop.
        drawing = App.footprint_shapes(None, result.footprint)
        holes = [coords for method, coords, options in drawing
                 if method == 'create_polygon' and options.get('fill') == '#F5FBFA']
        self.assertEqual(len(holes), 4)
        xs, ys = holes[0][::2], holes[0][1::2]
        self.assertAlmostEqual((max(xs)-min(xs))*.254, 1.9, places=4)
        self.assertAlmostEqual((max(ys)-min(ys))*.254, 0.8, places=4)

    def test_irfp_small_source_rounding_difference(self):
        raw = json.loads((Path(__file__).parent / 'fixtures/C2921.json').read_text(encoding='utf-8'))
        _, footprint, _, _, warnings = self.exporter.parse('C2921', raw)
        pad = next(p for p in footprint.pads if p.name == '1')
        self.assertEqual(pad.hole_length, 702760)
        self.assertEqual(pad.hole_size, 669300)
        self.assertTrue(any('0.002 mm' in w for w in warnings))

    def test_inconsistent_or_offset_slot_data_is_rejected(self):
        for length, points in [('0', '1 2 3 4'), ('7.4803', ''),
                               ('7.4803', 'nan 1 2 3'), ('7.4803', '1 2 3'),
                               ('1', '1 2 3 4'), ('7.4803', '1 2 3 4')]:
            with self.subTest(length=length, points=points):
                raw = copy.deepcopy(self.raw)
                shapes = raw['packageDetail']['dataStr']['shape']
                index = next(i for i, s in enumerate(shapes) if s.startswith('PAD~OVAL~'))
                fields = shapes[index].split('~')
                fields[13:15] = [length, points]
                shapes[index] = '~'.join(fields)
                with self.assertRaises(ConversionError):
                    self.exporter.export('C98732', raw)
