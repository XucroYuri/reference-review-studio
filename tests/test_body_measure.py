import math
import unittest

from tools.body_measure import attach, evidence_rows, metrics


def keypoints():
    points = [[0, 0] for _ in range(17)]
    points[0] = [150, 100]
    points[1] = [135, 110]
    points[2] = [165, 110]
    points[5] = [100, 200]
    points[6] = [200, 200]
    points[11] = [110, 300]
    points[12] = [190, 300]
    points[15] = [100, 500]
    points[16] = [200, 500]
    return points


ANCHOR = {'metrics': {
    'shoulder_head': {'mean': 0.7, 'std': 0.2, 'n': 50},
    'hip_shoulder': {'mean': 0.63, 'std': 0.12, 'n': 50},
    'leg_torso': {'mean': 1.5, 'std': 0.6, 'n': 50},
}}


class BodyMeasureTests(unittest.TestCase):
    def test_metrics_follow_anchor_formulas(self):
        confidence = [0.9] * 17
        row = metrics(keypoints(), confidence, [120, 90, 180, 150])
        self.assertIsNotNone(row)
        face_h, head_h, head_top = 60, 81, 69
        foot = 500 + head_h * 0.25
        self.assertAlmostEqual(row['head_body'], round((foot - head_top) / head_h, 3), places=3)
        self.assertAlmostEqual(row['shoulder_head'], round(100 / head_h, 3), places=3)
        self.assertAlmostEqual(row['hip_shoulder'], round(80 / 100, 3), places=3)
        self.assertAlmostEqual(row['leg_torso'], round((foot - 300) / 100, 3), places=3)

    def test_metrics_reject_weak_ankles_or_shoulders(self):
        confidence = [0.9] * 17
        confidence[15] = 0.2
        self.assertIsNone(metrics(keypoints(), confidence, [120, 90, 180, 150]))
        confidence[15] = 0.9
        confidence[5] = 0.4
        self.assertIsNone(metrics(keypoints(), confidence, [120, 90, 180, 150]))

    def test_evidence_rows_hold_the_score_and_respect_applicability(self):
        row = metrics(keypoints(), [0.9] * 17, [120, 90, 180, 150])
        rows = evidence_rows(row, ANCHOR, {'upper_body': True, 'waist_hips': True, 'legs': False})
        self.assertNotIn('legs', rows)
        self.assertIsNone(rows['upper_body']['score'])
        self.assertIn('实拍 0.700', rows['upper_body']['target'])
        self.assertEqual(rows['upper_body']['raw']['metric'], 'shoulder_head')
        self.assertEqual(rows['waist_hips']['raw']['metric'], 'hip_shoulder')

    def test_attach_does_not_overwrite_existing_evidence(self):
        row = metrics(keypoints(), [0.9] * 17, [120, 90, 180, 150])
        project = {'items': [dict(id='a', applicability={'upper_body': True, 'waist_hips': True, 'legs': True}),
                             dict(id='b'), dict(id='c'), dict(id='d')]}
        measured = {'a': dict(role='r', metrics=row), 'b': dict(role='missing', metrics=row),
                    'c': dict(role='r', metrics=row), 'd': dict(role='r', metrics=row)}
        auto = {'a': {'upper_body': {'score': 3, 'method': 'existing'}},
                'd': {'upper_body': {'score': 4}, 'waist_hips': {'score': 4}, 'legs': {'score': 4}}}
        merged, summary = attach(project, auto, measured, {'r': ANCHOR})
        self.assertEqual(merged['a']['upper_body'], {'score': 3, 'method': 'existing'})
        self.assertIn('waist_hips', merged['a'])
        self.assertNotIn('b', merged)
        self.assertIn('legs', merged['c'])
        self.assertEqual(summary['attached_items'], 2)
        self.assertEqual(summary['skipped_with_existing'], 1)
        self.assertEqual(summary['skipped_unknown_role'], 1)


if __name__ == '__main__':
    unittest.main()
