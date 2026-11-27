import json
from pathlib import Path
import tempfile
import unittest

from tools.body_consistency import cosine, mean, pairwise, vector
from tools.body_prompt import FRAMING_USE, fragment, inject

PROFILE = {
    'head_body': {'top': 2, 'top_text': '约7头身的匀称身材比例', 'top_share': 0.62},
    'silhouette': {'top': 3, 'top_text': '肩胯接近且腰部明显内收的沙漏型体型', 'top_share': 0.55},
    'curvature': {'top': 1, 'top_text': '曲线中等、自然匀称的体型', 'top_share': 0.44},
    'leg_torso': {'top': 0, 'top_text': '腿部明显偏长、腰线较高的体型', 'top_share': 0.4},
    'frame': {'top': 1, 'top_text': '骨架中等的体型', 'top_share': 0.7},
}
SIZE = {'head_body': 5, 'silhouette': 4, 'curvature': 4, 'leg_torso': 3, 'frame': 3}


def profile_with(dimension, probabilities):
    values = list(probabilities) + [0] * (SIZE[dimension] - len(probabilities))
    return {dim: {'probabilities': [0] * SIZE[dim] if dim != dimension else values}
            for dim in SIZE}


class BodyPromptTests(unittest.TestCase):
    def test_close_up_never_mentions_body(self):
        self.assertEqual(fragment(PROFILE, 'close'), '')
        prompt = '特写肖像。面部清晰，肤质自然。'
        self.assertEqual(inject(prompt, PROFILE, 'close'), prompt)

    def test_framing_limits_which_attributes_appear(self):
        for framing, allowed in FRAMING_USE.items():
            text = fragment(PROFILE, framing)
            if framing == 'close':
                self.assertEqual(text, '')
                continue
            for dimension in SIZE:
                label = {'head_body': '头身比', 'silhouette': '肩髋轮廓', 'curvature': '三围曲线',
                         'leg_torso': '腿身比', 'frame': '骨架'}[dimension]
                if dimension in allowed:
                    self.assertIn(label, text)
                else:
                    self.assertNotIn(label, text)

    def test_injection_replaces_previous_body_clause(self):
        prompt = '全身照。身体特征：头身比接近「旧描述」。面部清晰，无字。'
        out = inject(prompt, PROFILE, 'full')
        self.assertEqual(out.count('身体特征：'), 1)
        self.assertNotIn('旧描述', out)
        self.assertTrue(out.endswith('无字。'))
        self.assertLess(out.index('身体特征：'), out.index('面部清晰'))

    def test_unknown_framing_is_rejected(self):
        with self.assertRaises(ValueError):
            fragment(PROFILE, 'wide')


class ConsistencyTests(unittest.TestCase):
    def test_vector_and_distance(self):
        a = profile_with('head_body', [0.8, 0.2])
        b = profile_with('head_body', [0.7, 0.3])
        c = profile_with('head_body', [0.1, 0.9])
        va, vb, vc = vector(a), vector(b), vector(c)
        self.assertAlmostEqual(cosine(va, va), 1.0, places=6)
        self.assertGreater(cosine(va, vb), cosine(va, vc))
        self.assertEqual(len(mean([va, vb])), len(va))

    def test_pairwise_returns_each_pair_once(self):
        pairs = pairwise({'a': [1, 0], 'b': [0.9, 0.1], 'c': [0, 1]})
        self.assertEqual(len(pairs), 3)
        self.assertEqual({name for pair in pairs for name in pair[:2]}, {'a', 'b', 'c'})


if __name__ == '__main__':
    unittest.main()
