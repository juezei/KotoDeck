"""Exercise compatibility imports and data flows spanning the extracted modules."""
import importlib
import io
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from core import image_ocr, project, saves


class ModuleCompatibilityTests(unittest.TestCase):
    def test_original_module_aliases_share_state(self):
        for name, package in [('saves', 'library'), ('identity', 'library'), ('project', 'library'),
                              ('translator', 'translation'), ('image_ocr', 'ocr')]:
            with self.subTest(module=name):
                self.assertIs(importlib.import_module(f'core.{name}'),
                              importlib.import_module(f'core.{package}.{name}'))

    def test_translation_bundle_merge_keeps_existing_text(self):
        with tempfile.TemporaryDirectory() as root, patch.object(project, 'PROJECTS_DIR', root):
            source = project.Project('source')
            dest = project.Project('dest')
            source.save_cache({'old': '云端', 'new': '新增'})
            dest.save_cache({'old': '本地'})
            data, manifest = saves._pack_translation_bundle(source)
            self.assertEqual(manifest['cache_count'], 2)
            saves._apply_translation_bundle(dest, data)
            self.assertEqual(dest.load_cache(), {'old': '本地', 'new': '新增'})
            self.assertIs(project.get_cache_lock('dest'), project.get_cache_lock(dest.id))

    def test_render_without_ocr_service(self):
        buf = io.BytesIO()
        Image.new('RGB', (160, 60), 'white').save(buf, format='PNG')
        result = image_ocr.render_translated_image(buf.getvalue(), [{'dst': 'OK', 'box': [5, 5, 90, 40]}])
        with Image.open(io.BytesIO(result)) as rendered:
            self.assertEqual(rendered.format, 'PNG')
            self.assertEqual(rendered.size, (160, 60))
            self.assertGreater(len(rendered.getcolors(maxcolors=65536)), 1)
