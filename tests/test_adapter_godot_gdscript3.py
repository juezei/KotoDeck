"""Synthetic Godot 3 token buffers: UI literal sinks and malformed resources."""
import struct
import unittest

from adapters.godot.compiled import CompiledScripts
from adapters.godot.gdscript3 import ui_assignments


def buffer(tokens, values=('You win!', 'Debug only', 'res://image.png'), names=('text', 'debug')):
    identifiers = bytearray()
    for name in names:
        raw = (name + '\0').encode()
        identifiers.extend(struct.pack('<I', len(raw)))
        identifiers.extend(bytes(x ^ 0xb6 for x in raw))
    constants = bytearray()
    for value in values:
        raw = value.encode()
        constants.extend(struct.pack('<II', 4, len(raw)) + raw + bytes(-len(raw) % 4))
    stream = b''.join(struct.pack('<I', kind | 128 | (index << 8)) if index else bytes([kind])
                      for kind, index in tokens)
    return struct.pack('<4s5I', b'GDSC', 13, len(names), len(values), 0, len(tokens)) + identifiers + constants + stream


class Godot3StaticUITests(unittest.TestCase):
    def test_ui_sink_extracts_english_and_keeps_debug_and_resource_paths_out(self):
        assignment = lambda field, value: [(84, 0), (1, field), (23, 0), (2, value), (89, 0)]
        data = buffer(assignment(0, 0) + assignment(1, 1) + assignment(0, 2))
        scripts = CompiledScripts()
        rows = scripts.ingest('Level/level.gdc', data)
        self.assertEqual([r['text'] for r in rows], ['You win!'])
        self.assertEqual((rows[0]['kind'], scripts.read), ('ui', 1))
        self.assertEqual(rows, ui_assignments('Level/level.gdc', data))

    def test_concatenated_expression_and_unused_constant_are_not_complete_labels(self):
        data = buffer([(84, 0), (1, 0), (23, 0), (2, 0), (10, 0), (2, 1), (89, 0)])
        self.assertEqual(ui_assignments('label.gdc', data), [])

    def test_invalid_constant_reference_is_rejected(self):
        data = buffer([(84, 0), (1, 0), (23, 0), (2, 4), (89, 0)])
        with self.assertRaisesRegex(ValueError, 'token reference'):
            ui_assignments('bad.gdc', data)

    def test_truncated_and_unsupported_buffers_are_rejected(self):
        data = buffer([(84, 0), (1, 0), (23, 0), (2, 0), (89, 0)])
        for bad in (data[:12], data[:-1], data + b'bad', data[:4] + struct.pack('<I', 12) + data[8:]):
            with self.subTest(size=len(bad)):
                with self.assertRaises((ValueError, struct.error)):
                    ui_assignments('bad.gdc', bad)


if __name__ == '__main__':
    unittest.main()
