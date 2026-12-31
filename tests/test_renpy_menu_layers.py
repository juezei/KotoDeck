"""Literal Ren'Py menu layout and the isolated Butterfly Soup RPA."""
import io
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

from adapters import renpy_menu_composites
from core.library.cover_extractor import local_art


class RenPyMenuLayers(unittest.TestCase):
    def test_butterfly_soup_both_pan_backgrounds_are_preview_only(self):
        root = Path(os.environ.get('KOTODECK_REAL_SAMPLES', 'D:/download/KotoDeck测试'))
        archive = next((root / 'renpy-butterfly-soup').rglob('archive.rpa'), None)
        if not archive:
            self.skipTest('需要 Butterfly Soup 的隔离归档样本')
        art = list(local_art(archive.parents[1], 'renpy'))
        self.assertEqual(art[0]['cover_role'], '标题层')
        self.assertNotIn('主图', {item['cover_role'] for item in art})
        previews = [item for item in art if item['cover_role'] == '主菜单预览']
        self.assertEqual({item['external_id'] for item in previews}, {
            'archive.rpa/gui/titleScreen.png + gui/title.png',
            'archive.rpa/gui/titleScreen2.png + gui/title.png',
        })
        self.assertNotEqual(previews[0]['raw'], previews[1]['raw'])
        with Image.open(io.BytesIO(art[0]['raw'])) as title:
            logo = title.convert('RGBA')
        for item in previews:
            with Image.open(io.BytesIO(item['raw'])) as image:
                self.assertEqual(image.size, (1366, 768))
                # titleFade3: xalign 0.5, yalign 0.24. Compare fully opaque pixels only.
                mask = logo.getchannel('A').point(lambda value: 255 if value == 255 else 0)
                self.assertIsNotNone(mask.getbbox())
                result = logo.convert('RGB')
                result.paste(image.crop((298, 70, 1068, 547)), mask=mask)
                self.assertEqual(result.tobytes(), logo.convert('RGB').tobytes())

    def test_static_pair_requires_proven_order_and_position(self):
        def png(image):
            stream = io.BytesIO()
            image.save(stream, format='PNG')
            return stream.getvalue()

        title = Image.new('RGBA', (240, 140))
        title.putpixel((0, 0), (255, 255, 255, 255))
        members = {'options.rpy': b'define config.screen_width = 640\ndefine config.screen_height = 360',
                   'bg.png': png(Image.new('RGB', (640, 360)))}

        def compose(lines):
            menu = ('screen main_menu():\n    ' + '\n    '.join(lines)).encode()
            with patch('adapters.renpy.menu_layers.read_rpa_member', side_effect=lambda _, name, limit: members.get(name)):
                return list(renpy_menu_composites('test.rpa', menu, {'title.png': png(title)}, 1 << 20))

        bg, logo = 'add "bg.png"', 'add "title.png"'
        [(_, _, image, manual)] = compose([bg, logo])
        self.assertFalse(manual)
        with Image.open(io.BytesIO(image)) as composed:
            self.assertEqual(composed.getpixel((0, 0)), (255, 255, 255))
        for sequence in ([logo, bg], [bg, logo + ' at unknown'], ['# ' + bg, logo], [bg, logo, bg]):
            self.assertFalse(compose(sequence))
