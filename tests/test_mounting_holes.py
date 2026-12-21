import json
from pathlib import Path
import struct
import tempfile
import unittest

import olefile

from assistant.exporter import ConversionError, Exporter


class MountingHoleTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads((Path(__file__).parent / 'fixtures/C2977290.json').read_text(encoding='utf-8'))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.exporter = Exporter(Path(self.temp.name))

    def test_connector_preserves_eighteen_pins_and_two_unplated_holes(self):
        try:
            result = self.exporter.export('C2977290', self.raw)
        except ConversionError as exc:
            self.fail(str(exc))
        numbers = sorted(str(i) for i in range(1, 19))
        self.assertEqual(result.pin_numbers, numbers)
        self.assertEqual(result.pad_numbers, numbers)
        with olefile.OleFileIO(result.pcblib) as lib:
            blob = lib.openstream(['C2977290_FP', 'Data']).read()
        offset = 4 + struct.unpack_from('<I', blob)[0]
        names = []
        holes = []
        for _ in range(20):
            self.assertEqual(blob[offset], 2)
            offset += 1
            blocks = []
            for _ in range(6):
                size, = struct.unpack_from('<I', blob, offset)
                offset += 4
                blocks.append(blob[offset:offset+size])
                offset += size
            name = blocks[0][1:].decode('ascii')
            data = blocks[4]
            if data[60]:
                names.append(name)
                continue
            self.assertEqual(name, '')
            self.assertEqual(data[0], 74)
            self.assertEqual(data[49:52], b'\x01' * 3)
            self.assertEqual(struct.unpack_from('<7i', data, 21), (629920,) * 7)
            self.assertEqual(data[101:103], b'\x00\x01')
            holes.append(struct.unpack_from('<ii', data, 13))
        self.assertEqual(sorted(names), numbers)
        self.assertCountEqual(holes, [(-6102300, -1181150), (6102400, -1181150)])

    def test_invalid_hole_geometry_is_rejected_before_export(self):
        shapes = self.raw['packageDetail']['dataStr']['shape']
        index = next(i for i, shape in enumerate(shapes) if shape.startswith('HOLE~'))
        for replacement in ('HOLE~3923.607~3013.906~0~gge235~0',
                            'HOLE~nan~3013.906~6.2992~gge235~0',
                            'HOLE~3923.607~3013.906~-1~gge235~0',
                            'HOLE~3923.607~3013.906~6.2992~gge235~0~unknown'):
            with self.subTest(hole=replacement):
                shapes[index] = replacement
                with self.assertRaises(ConversionError):
                    self.exporter.export('C2977290', self.raw)
