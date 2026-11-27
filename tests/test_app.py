import json
from pathlib import Path
import tempfile
import unittest

from app import Studio
from tools.summarize_feedback import summarize, summarize_likeness


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()
        self.auto = {'score': 4, 'method': 'test', 'provisional': True}
        (self.root / 'project.json').write_text(json.dumps({'items': [
            dict(id='sample', batch='pilot', role='demo', title='Test', image='output.png')]}))
        (self.root / 'auto.json').write_text(json.dumps({'sample': {'pose': self.auto}}))
        self.studio = Studio(self.root)

    def test_history_preserves_zero_and_distinct_states(self):
        self.studio.feedback(dict(item='sample', dimension='pose', score=4, note='First pass'))
        self.studio.feedback(dict(item='sample', dimension='pose', score=0, note='Wrong pose'))
        self.studio.feedback(dict(item='sample', dimension='legs', score=None, state='not_applicable'))
        e = self.studio.export()
        self.assertEqual(e['human']['sample']['pose']['score'], 0)
        self.assertEqual(e['human']['sample']['legs']['state'], 'not_applicable')
        self.assertEqual(e['changes'][1]['previous_score'], 4)
        self.assertEqual(e['changes'][1]['automatic'], self.auto)
        row = next(r for r in summarize(e) if r['dimension'] == 'pose')
        self.assertEqual(row['mean_human_minus_ai'], -4)
        self.assertEqual(row['low_human'], ['sample'])

    def test_likeness_is_independent_and_records_algorithm_disagreement(self):
        evidence = {'face': {**self.auto, 'score': 5}}
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, seen_automatic={}))
        self.studio.feedback(dict(item='sample', dimension='likeness', score=0, note='Different impression', seen_automatic=evidence))
        export = self.studio.export()
        self.assertEqual(export['likeness']['sample']['decision'], 'no')
        self.assertEqual(export['likeness_changes'][1]['previous_decision'], 'yes')
        self.assertEqual(export['likeness_changes'][1]['automatic'], evidence)
        self.assertNotIn('likeness', export['human']['sample'])
        group = summarize_likeness(export)[0]
        self.assertEqual(group['no'], 1)
        self.assertEqual(group['disagreements'][0]['face_ai_score'], 5)

    def test_wrong_state_stale_score_and_bad_paths(self):
        for entry in (dict(score=6), dict(score=True), dict(score=4, state='not_applicable'),
                      dict(score=4, seen_automatic=None)):
            with self.assertRaises(ValueError):
                self.studio.feedback(dict(item='sample', dimension='pose', **entry))
        with self.assertRaises(ValueError):
            self.studio.asset('../escape.png')
        with self.assertRaises(ValueError):
            self.studio.asset('project.json')
        (self.root / 'link.png').symlink_to(self.root.parent / 'escape.png')
        with self.assertRaises(ValueError):
            self.studio.asset('link.png')


if __name__ == '__main__':
    unittest.main()
