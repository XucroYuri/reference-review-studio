import unittest

from albums import REASONS, square_crop


class CropTests(unittest.TestCase):
    def test_square_is_inside_image_and_keeps_head_margin(self):
        box, clipped = square_crop(1000, 1600, [420, 380, 540, 500])
        self.assertFalse(clipped)
        x, y, side = box
        self.assertEqual(side, 282)
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + side, 1000)
        self.assertLessEqual(y + side, 1600)
        self.assertLess(y, 380)

    def test_narrow_portrait_does_not_overflow(self):
        box, clipped = square_crop(300, 900, [120, 100, 180, 170])
        x, y, side = box
        self.assertLessEqual(side, 300)
        self.assertLessEqual(x + side, 300)
        self.assertLessEqual(y + side, 900)
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertIn(clipped, (True, False))

    def test_head_near_top_edge_reports_clipping(self):
        _, clipped = square_crop(800, 800, [360, 20, 440, 120])
        self.assertTrue(clipped)

    def test_face_at_image_bottom_is_clamped(self):
        x, y, side = square_crop(600, 600, [280, 540, 320, 590])[0]
        self.assertLessEqual(y + side, 600)
        for reason in REASONS.values():
            self.assertTrue(reason)


if __name__ == '__main__':
    unittest.main()
