import json
from pathlib import Path
import unittest

from tools.wardrobe import choose, load, palette, wardrobe_fragment

CATALOG = load()


class WardrobeTests(unittest.TestCase):
    def test_every_look_produces_a_clause_at_every_framing(self):
        for look in CATALOG['looks']:
            for framing in ('close', 'upper', 'medium', 'full'):
                text = wardrobe_fragment(look, framing)
                self.assertIn('服饰：', text)
                self.assertGreater(len(text), 6)

    def test_close_up_hides_shoes_and_hem(self):
        look = choose(CATALOG, 'knit_dress')
        text = wardrobe_fragment(look, 'close')
        for hidden in ('低跟单鞋', '及膝裙长', '鞋为'):
            self.assertNotIn(hidden, text)

    def test_full_look_lists_shoes_and_safety_clause(self):
        look = choose(CATALOG, 'silk_blouse_skirt')
        text = wardrobe_fragment(look, 'full', palette(CATALOG, look))
        self.assertIn('尖头中跟鞋', text)
        self.assertIn('正常成人着装', text)
        self.assertIn('主色为', text)

    def test_selection_avoids_reused_looks_and_contrast_baseline(self):
        used = {look['id'] for look in CATALOG['looks'] if look['id'] != 'trench_jeans'}
        self.assertEqual(choose(CATALOG, used=sorted(used))['id'], 'trench_jeans')
        picked = choose(CATALOG, used=('knit_dress',))
        self.assertNotEqual(picked['id'], 'knit_dress')

    def test_catalog_is_complete_and_tasteful(self):
        ids = [look['id'] for look in CATALOG['looks']]
        self.assertEqual(len(ids), len(set(ids)))
        for look in CATALOG['looks']:
            for framing in ('close', 'upper', 'medium', 'full'):
                self.assertIn(framing, look['visible'])
            self.assertIn('正常成人着装', wardrobe_fragment(look, 'full'))

    def test_unknown_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            wardrobe_fragment(CATALOG['looks'][0], 'wide')
        with self.assertRaises(ValueError):
            choose(CATALOG, 'does_not_exist')


if __name__ == '__main__':
    unittest.main()
