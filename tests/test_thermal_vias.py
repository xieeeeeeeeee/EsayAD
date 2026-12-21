import json
from pathlib import Path
import struct
import tempfile
import unittest

import olefile

from assistant.exporter import ConversionError, Exporter


class ThermalViaTests(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).parent / 'fixtures/C15051.json'
        self.raw = json.loads(fixture.read_text(encoding='utf-8'))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.exporter = Exporter(Path(temp.name))

    def test_mp1584_keeps_ep_and_four_plated_holes_on_pin_9(self):
        try:
            result = self.exporter.export('C15051', self.raw)
        except ConversionError as exc:
            self.fail(str(exc))
        self.assertEqual(result.pin_numbers, [str(n) for n in range(1, 10)])
        self.assertEqual(result.pad_numbers, result.pin_numbers)
        with olefile.OleFileIO(result.pcblib) as library:
            blob = library.openstream(['C15051_FP', 'Data']).read()
        offset = 4 + struct.unpack_from('<I', blob)[0]
        holes = set()
        for _ in range(13):
            self.assertEqual(blob[offset], 2)
            offset += 1
            blocks = []
            for _ in range(6):
                size, = struct.unpack_from('<I', blob, offset)
                offset += 4
                blocks.append(blob[offset:offset+size])
                offset += size
            number = blocks[0][1:].decode('ascii')
            pad = blocks[4]
            x, y, sx, sy = struct.unpack_from('<iiii', pad, 13)
            drill, = struct.unpack_from('<i', pad, 45)
            if drill:
                self.assertEqual(number, '9')
                self.assertEqual((pad[0], pad[49], pad[60]), (74, 1, 1))
                self.assertEqual((sx, sy, drill), (240000, 240000, 120000))
                holes.add((x, y))
            elif number == '9':
                self.assertEqual((pad[0], sx, sy), (1, 787400, 787400))
        self.assertEqual(holes, {(196900, 196800), (-196800, 196800),
                                 (-196800, -196900), (196900, -196900)})

    def test_via_outside_pad_or_invalid_drill_is_rejected(self):
        shapes = self.raw['packageDetail']['dataStr']['shape']
        index = next(i for i, shape in enumerate(shapes) if shape.startswith('VIA~'))
        for replacement in ('VIA~4005~3000~2.4~~0.6~gge1050~0',
                            'VIA~4000~3000~2.4~~2~gge1050~0'):
            with self.subTest(via=replacement):
                shapes[index] = replacement
                with self.assertRaises(ConversionError):
                    self.exporter.export('C15051', self.raw)
