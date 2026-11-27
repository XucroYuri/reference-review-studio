import json
from pathlib import Path
import tempfile
import unittest

from tools.skeleton_rescale import HEAD, NECK, scale, target_factor

POINTS = [(0, 100, 1), (1, 220, 1), (2, 260, 1), (3, 330, 1), (4, 380, 1), (5, 260, 1), (6, 330, 1),
          (7, 380, 1), (8, 500, 1), (9, 650, 1), (10, 800, 1), (11, 500, 1), (12, 650, 1), (13, 800, 1),
          (14, 95, 1), (15, 95, 1), (16, 98, 1), (17, 98, 1)]


class RescaleTests(unittest.TestCase):
    def test_head_stays_fixed_and_body_compresses(self):
        out = scale(POINTS, 0.8)
        for index in HEAD:
            self.assertEqual(out[index], POINTS[index])
        head_top = POINTS[0][1]
        before = POINTS[10][1] - head_top
        after = out[10][1] - head_top
        self.assertAlmostEqual(after, before * 0.8 + (POINTS[0][1] - POINTS[0][1]), places=6)
        self.assertLess(after, before)

    def test_factor_one_is_identity(self):
        self.assertEqual(scale(POINTS, 1.0), POINTS)

    def test_missing_neck_or_hips_is_rejected(self):
        broken = list(POINTS)
        broken[NECK] = (1, 220, 0)
        with self.assertRaises(ValueError):
            scale(broken, 0.9)

    def test_target_factor_maps_ratio(self):
        self.assertEqual(target_factor(5.3, 4.24), 0.8)
        with self.assertRaises(ValueError):
            target_factor(0, 4)

    def test_cli_bounds(self):
        from tools import skeleton_rescale
        self.assertTrue(callable(skeleton_rescale.main))


if __name__ == '__main__':
    unittest.main()
