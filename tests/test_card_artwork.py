"""Offline checks for legacy title evidence at the two library card ratios."""
from unittest import TestCase

from core.library.cover_visibility import cover_layout


class CardArtworkTests(TestCase):
    def test_damaged_bounds_cannot_authorize_a_crop(self):
        # Dusk City, historical 616×353 API capsule, and the 600×900 export #22.
        damaged = (
            None, [None], [[0, 1]], [['0', 0, 1, 1]], [[.7, .5, .2, .8]],
            [[.2, .5, float('nan'), .8]], [[.2, .2, .8, .8], [.4, .4, .4, .6]],
        )
        for width, height, portrait in ((616, 353, False), (600, 900, True)):
            for regions in damaged:
                with self.subTest(portrait=portrait, regions=regions):
                    layout = cover_layout(width, height, regions, portrait=portrait)
                    self.assertTrue(layout['contain'])

    def test_measured_dusk_city_can_still_fill_landscape(self):
        # Measured on dec23-04 observed.cover, not the 460×215 comparison image.
        boxes = [[.10714, .21875, .73214, .6875]]
        self.assertFalse(cover_layout(616, 353, boxes)['contain'])
        self.assertTrue(cover_layout(616, 353, boxes, portrait=True)['contain'])
        self.assertTrue(cover_layout(616, 353, boxes, complete=True)['contain'])
