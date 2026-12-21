import json
from pathlib import Path
import struct
import tempfile
import unittest

import olefile

from assistant.exporter import Exporter


class ElectricalIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.exporter = Exporter(Path(tmp.name))
        self.raw = json.loads((Path(__file__).parent / 'fixtures/C77967.json').read_text(encoding='utf-8-sig'))

    def test_document_graphics_do_not_become_internal_copper(self):
        _, fp, *_ = self.exporter.parse('C77967', self.raw)
        self.assertTrue(any(a.layer == 58 for a in fp.arcs))
        self.assertFalse(any(a.layer == 8 for a in fp.arcs))

    def test_explicit_paste_regions_do_not_get_duplicate_automatic_paste(self):
        result = self.exporter.export('C77967', self.raw)
        with olefile.OleFileIO(result.pcblib) as lib:
            data = lib.openstream(['C77967_FP', 'Data']).read()
        offset = 4 + struct.unpack_from('<I', data)[0]
        for _ in range(33):
            self.assertEqual(data[offset], 2)
            offset += 1
            blocks = []
            for _ in range(6):
                length, = struct.unpack_from('<I', data, offset)
                offset += 4
                blocks.append(data[offset:offset+length]); offset += length
            body = blocks[4]
            self.assertEqual(body[101:103], bytes([2, 2]))
            self.assertEqual(struct.unpack_from('<i', body, 86)[0], -39370000)
            self.assertEqual(struct.unpack_from('<i', body, 90)[0], 19690)

    def test_electrical_types(self):
        raw = self.raw
        shapes = raw['dataStr']['shape']
        pins = [i for i,s in enumerate(shapes) if s.startswith('P~')]
        for i, t in zip(pins, ('0','1','2','3','4')):
            fields = shapes[i].split('~')
            fields[2] = t
            shapes[i] = '~'.join(fields)
        symbol, *_ = self.exporter.parse('C77967', raw)
        self.assertEqual([p.electrical for p in symbol.pins[:5]], [4,0,1,2,7])
