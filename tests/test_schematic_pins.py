import json
from pathlib import Path
import struct
import tempfile
import unittest

import olefile

from assistant.exporter import Exporter
from tests.test_model_link import records


FIXTURES = Path(__file__).parent / 'fixtures'


class SchematicPinTests(unittest.TestCase):
    def export_fixture(self, part):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        raw = json.loads((FIXTURES / f'{part}.json').read_text(encoding='utf-8-sig'))
        result = Exporter(Path(self.temp.name)).export(part, raw)
        with olefile.OleFileIO(result.schlib) as library:
            return library.openstream([part, 'Data']).read()

    def test_apm32_pin_contact_is_at_the_outer_end_on_all_four_sides(self):
        blob = self.export_fixture('C526189')
        offset = 0
        pins = {}
        while offset < len(blob):
            header, = struct.unpack_from('<I', blob, offset)
            size = header & 0xFFFFFF
            payload = blob[offset + 4:offset + 4 + size]
            offset += size + 4
            if header >> 24 != 1:
                continue
            end_description = 13 + payload[12]
            flags = payload[end_description + 2]
            length, x, y = struct.unpack_from('<hhh', payload, end_description + 3)
            name_start = end_description + 14
            end_name = name_start + payload[name_start - 1]
            end_number = end_name + 1 + payload[end_name]
            number = payload[end_name + 1:end_number].decode('ascii')
            dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[flags & 3]
            pins[number] = ((x, y), (x + dx*length, y + dy*length))
        self.assertEqual(len(pins), 100)
        self.assertEqual(pins['1'], ((-135, 120), (-145, 120)))   # Left
        self.assertEqual(pins['48'], ((100, -160), (100, -170))) # Bottom
        self.assertEqual(pins['72'], ((135, 90), (145, 90)))     # Right
        self.assertEqual(pins['81'], ((70, 160), (70, 170)))      # Top

    def test_comment_uses_component_model_and_supplier_part_keeps_catalog_id(self):
        data = records(self.export_fixture('C313021'))
        comments = [r['Text'] for r in data if r.get('Name') == 'Comment']
        supplier_parts = [r['Text'] for r in data if r.get('Name') == 'Supplier Part']
        self.assertEqual(comments, ['SIT1050T'])
        self.assertEqual(supplier_parts, ['C313021'])
