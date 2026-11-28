import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

import app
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

    def test_coverage_counts_evidence_rows_and_scored_rows(self):
        self.studio.auto = None
        (self.root / 'auto.json').write_text(json.dumps({'sample': {
            'pose': self.auto,
            'face': dict(score=None, method='evidence without a star'),
            'expression': dict(score=2, method='scored')}}, ensure_ascii=False), encoding='utf-8')
        self.studio = Studio(self.root)
        coverage = self.studio.coverage()
        self.assertEqual(coverage['items'], 1)
        self.assertEqual(coverage['total'], 1)
        self.assertEqual(coverage['dimensions']['pose']['items'], 1)
        self.assertEqual(coverage['dimensions']['pose']['scored'], 1)
        self.assertEqual(coverage['dimensions']['face']['items'], 1)
        self.assertEqual(coverage['dimensions']['face']['scored'], 0)
        self.assertEqual(coverage['dimensions']['legs']['items'], 0)
        export = self.studio.export()
        self.assertEqual(export['coverage']['dimensions']['expression']['scored'], 1)

    def test_reviewer_is_stored_validated_and_exported(self):
        self.studio.feedback(dict(item='sample', dimension='pose', score=3, reviewer='小林'))
        self.assertEqual(self.studio.ratings()['sample']['pose']['reviewer'], '小林')
        export = self.studio.export()
        self.assertEqual(export['human']['sample']['pose']['reviewer'], '小林')
        self.assertEqual(export['changes'][0]['reviewer'], '小林')
        self.studio.undo(dict(item='sample', dimension='pose', reviewer='小林'))
        self.assertEqual(self.studio.export()['changes'][-1]['reviewer'], '小林')
        for bad in (5, 'x' * 41):
            with self.assertRaises(ValueError):
                self.studio.feedback(dict(item='sample', dimension='pose', score=2, reviewer=bad))

    def test_old_database_gets_reviewer_columns(self):
        import sqlite3
        root = self.root
        with sqlite3.connect(root / 'reviews.sqlite3') as conn:
            conn.executescript('''
                DROP TABLE IF EXISTS ratings; DROP TABLE IF EXISTS changes;
                CREATE TABLE ratings (item TEXT, dimension TEXT, score INTEGER, note TEXT NOT NULL,
                    state TEXT NOT NULL, updated TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (item, dimension));
                CREATE TABLE changes (id INTEGER PRIMARY KEY, item TEXT, dimension TEXT, score INTEGER, note TEXT,
                    state TEXT, previous_score INTEGER, previous_note TEXT, previous_state TEXT, automatic TEXT,
                    updated TEXT DEFAULT CURRENT_TIMESTAMP);
            ''')
            conn.execute("INSERT INTO ratings(item,dimension,score,note,state) VALUES('sample','pose',2,'','rated')")
        self.studio = Studio(root)
        self.assertEqual(self.studio.ratings()['sample']['pose']['reviewer'], '')
        self.studio.feedback(dict(item='sample', dimension='pose', score=4, reviewer='评审'))
        self.assertEqual(self.studio.ratings()['sample']['pose']['reviewer'], '评审')

    def test_autofill_fills_pending_applicable_dimensions_and_keeps_human_rows(self):
        (self.root / 'auto.json').write_text(json.dumps({'sample': {
            'pose': self.auto,
            'face': {'score': 3, 'method': 'imported face metric'},
            'expression': {'score': None, 'method': 'withheld'}}}), encoding='utf-8')
        self.studio = Studio(self.root)
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, reviewer='小林'))
        self.studio.feedback(dict(item='sample', dimension='pose', score=2, reviewer='小林'))
        result = self.studio.autofill({'item': 'sample'})
        self.assertEqual(set(result['filled']), {'face'})
        self.assertEqual(result['filled']['face']['score'], 3)
        decisions = self.studio.ratings()['sample']
        self.assertEqual(decisions['pose']['score'], 2)
        self.assertEqual(decisions['pose']['reviewer'], '小林')
        self.assertEqual(decisions['face']['reviewer'], '系统')
        self.assertIn('系统默认', decisions['face']['note'])
        self.assertNotIn('artifacts', decisions)
        second = self.studio.autofill({'item': 'sample'})
        self.assertEqual(second['count'], 0)
        with self.assertRaises(ValueError):
            self.studio.autofill({'item': 'missing'})

    def test_autofill_respects_applicability(self):
        (self.root / 'project.json').write_text(json.dumps({'items': [
            dict(id='sample', batch='pilot', role='demo', title='Test', image='output.png',
                 applicability=dict(pose=False, waist_hips=False, legs=False))]}), encoding='utf-8')
        (self.root / 'auto.json').write_text(json.dumps({'sample': {
            'pose': self.auto, 'face': {'score': 3, 'method': 'm'}}}), encoding='utf-8')
        self.studio = Studio(self.root)
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, reviewer='小林'))
        result = self.studio.autofill({'item': 'sample'})
        self.assertNotIn('pose', result['filled'])
        self.assertIn('face', result['filled'])
        self.assertNotIn('artifacts', result['filled'])
        self.assertNotIn('pose', self.studio.ratings().get('sample', {}))

    def test_autofill_requires_approval_and_does_not_restore_as_human(self):
        (self.root / 'auto.json').write_text(json.dumps({'sample': {
            'face': {'score': 3, 'method': 'imported face metric'}}}), encoding='utf-8')
        self.studio = Studio(self.root)
        with self.assertRaises(ValueError):
            self.studio.autofill({'item': 'sample'})
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, reviewer='小林'))
        self.studio.autofill({'item': 'sample'})
        self.studio.feedback(dict(item='sample', dimension='face', score=2, reviewer='小林'))
        self.studio.undo({'item': 'sample', 'dimension': 'face', 'reviewer': '小林'})
        restored = self.studio.ratings()['sample']['face']
        self.assertEqual(restored['score'], 3)
        self.assertEqual(restored['reviewer'], '系统')
        exported = self.studio.export()
        self.assertEqual(exported['human']['sample']['face']['score'], 3)

    def test_preference_levels_derive_identity_and_aesthetic(self):
        result = self.studio.preference(dict(item='sample', level=2, reason='显老', reviewer='小林'))
        self.assertEqual(result['level'], 2)
        self.assertEqual(result['preference']['score'], 2)
        self.assertEqual(result['likeness']['score'], 1)
        self.assertEqual(result['aesthetic']['score'], 0)
        self.assertEqual(result['aesthetic']['note'], '显老')
        self.assertIn('likeness', result['written'])
        export = self.studio.export()
        self.assertEqual(export['preference']['sample']['level'], 2)
        self.assertEqual(export['preference']['sample']['reason'], '显老')
        self.assertEqual(export['likeness']['sample']['decision'], 'yes')
        # Change to a neutral level: identity becomes pending, aesthetic becomes acceptable.
        second = self.studio.preference(dict(item='sample', level=3))
        self.assertEqual(second['likeness']['state'], 'pending')
        self.assertEqual(second['aesthetic']['score'], 1)
        third = self.studio.preference(dict(item='sample', level=5))
        self.assertEqual(third['likeness']['score'], 0)
        self.assertEqual(third['aesthetic']['score'], 1)
        with self.assertRaises(ValueError):
            self.studio.preference(dict(item='sample', level=0))
        with self.assertRaises(ValueError):
            self.studio.preference(dict(item='sample', level=2, reason='没理由'))
        with self.assertRaises(ValueError):
            self.studio.preference(dict(item='missing', level=1))

    def test_preference_undo_group_restores_all_derived_rows(self):
        self.studio.preference(dict(item='sample', level=2, reason='表情改变'))
        # Undo in the same order the client receives from the written list.
        self.studio.undo(dict(item='sample', dimension='preference', reviewer=''))
        self.studio.undo(dict(item='sample', dimension='likeness', reviewer=''))
        self.studio.undo(dict(item='sample', dimension='aesthetic', reviewer=''))
        self.assertNotIn('preference', self.studio.ratings().get('sample', {}))
        self.assertNotIn('likeness', self.studio.ratings().get('sample', {}))
        self.assertNotIn('aesthetic', self.studio.ratings().get('sample', {}))

    def test_aesthetic_action_sets_identity_and_reason_atomically(self):
        result = self.studio.aesthetic(dict(item='sample', reason='显老', reviewer='小林'))
        self.assertTrue(result['likeness_written'])
        self.assertEqual(result['likeness']['score'], 1)
        self.assertEqual(result['aesthetic']['score'], 0)
        self.assertEqual(result['aesthetic']['note'], '显老')
        export = self.studio.export()
        self.assertEqual(export['likeness']['sample']['decision'], 'yes')
        self.assertEqual(export['aesthetic']['sample']['reason'], '显老')
        self.assertEqual(export['human']['sample']['aesthetic']['score'], 0)
        # Undo the composite action in the same order as the desk: aesthetic, then identity.
        self.studio.undo(dict(item='sample', dimension='aesthetic', reviewer='小林'))
        self.assertNotIn('aesthetic', self.studio.ratings()['sample'])
        self.studio.undo(dict(item='sample', dimension='likeness', reviewer='小林'))
        self.assertNotIn('likeness', self.studio.ratings().get('sample', {}))

    def test_aesthetic_rejects_unknown_reason_and_keeps_prior_identity(self):
        with self.assertRaises(ValueError):
            self.studio.aesthetic(dict(item='sample', reason='没理由'))
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1))
        result = self.studio.aesthetic(dict(item='sample', reason='表情改变'))
        self.assertFalse(result['likeness_written'])
        with self.assertRaises(ValueError):
            self.studio.feedback(dict(item='sample', dimension='aesthetic', score=2))
        with self.assertRaises(ValueError):
            self.studio.aesthetic(dict(item='missing', reason='显老'))

    def test_summarizer_ignores_aesthetic_preference_rows(self):
        from tools.summarize_feedback import summarize
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1))
        self.studio.aesthetic(dict(item='sample', reason='表情改变'))
        rows = summarize(self.studio.export())
        self.assertEqual(rows, [])  # no similarity dimension rows

    def test_recheck_sampling_payload_and_history(self):
        studio = Studio(self.root, recheck_rate=1.0)
        self.assertEqual(studio.recheck_pending(), set())
        studio.feedback(dict(item='sample', dimension='likeness', score=1, seen_automatic={}))
        self.assertEqual(studio.recheck_pending(), {'sample'})
        self.assertTrue(list(studio.items_payload())[0]['recheck'])
        studio.feedback(dict(item='sample', dimension='likeness', score=0, recheck=True, seen_automatic={}))
        self.assertEqual(studio.recheck_pending(), set())
        self.assertFalse(list(studio.items_payload())[0]['recheck'])
        export = studio.export()
        self.assertEqual(export['likeness_changes'][0]['recheck'], 0)
        self.assertEqual(export['likeness_changes'][-1]['recheck'], 1)

    def test_recheck_defaults_off_and_validates_boolean(self):
        self.assertEqual(Studio(self.root).recheck_pending(), set())
        with self.assertRaises(ValueError):
            self.studio.feedback(dict(item='sample', dimension='likeness', score=1, recheck='yes', seen_automatic={}))

    def test_progress_counts_judged_items_per_batch(self):
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, seen_automatic={}))
        progress = self.studio.progress()
        self.assertEqual(progress['pilot'], dict(total=1, judged=1))
        self.studio.feedback(dict(item='sample', dimension='likeness', score=None, state='pending', seen_automatic={}))
        self.assertEqual(self.studio.progress()['pilot']['judged'], 0)
        self.assertEqual(self.studio.export()['progress']['pilot']['judged'], 0)

    def test_export_schema_reports_new_dimension(self):
        export = self.studio.export()
        self.assertEqual(export['schema'], 3)
        self.assertIn('artifacts', export['dimensions'])
        self.assertEqual(len(export['dimensions']), 11)
        self.assertEqual(export['orphan_ratings'], 0)
        self.assertEqual(export['orphan_items'], [])

    def test_orphan_ratings_are_reported_not_surfaced(self):
        with sqlite3.connect(self.studio.db) as conn:
            conn.execute("INSERT INTO ratings(item,dimension,score,note,state) VALUES('gone','pose',3,'','rated')")
        self.assertNotIn('gone', self.studio.ratings())
        export = self.studio.export()
        self.assertEqual(export['orphan_ratings'], 1)
        self.assertEqual(export['orphan_items'], ['gone'])
        self.assertNotIn('gone', export['human'])

    def test_undo_restores_previous_value_and_first_decision(self):
        self.studio.feedback(dict(item='sample', dimension='pose', score=4))
        self.assertEqual(self.studio.ratings()['sample']['pose']['score'], 4)
        result = self.studio.undo(dict(item='sample', dimension='pose'))
        self.assertEqual(result['state'], 'pending')
        self.assertIsNone(result['score'])
        self.assertNotIn('pose', self.studio.ratings().get('sample', {}))
        history = self.studio.export()['changes']
        self.assertEqual(len(history), 2)
        self.assertEqual(history[-1]['previous_score'], 4)
        self.studio.feedback(dict(item='sample', dimension='pose', score=4))
        self.studio.feedback(dict(item='sample', dimension='pose', score=2))
        self.studio.undo(dict(item='sample', dimension='pose'))
        self.assertEqual(self.studio.ratings()['sample']['pose']['score'], 4)

    def test_undo_requires_a_history_row(self):
        with self.assertRaises(ValueError):
            self.studio.undo(dict(item='sample', dimension='pose'))

    def test_undo_likeness_restores_decision(self):
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, seen_automatic={}))
        self.studio.feedback(dict(item='sample', dimension='likeness', score=0, seen_automatic={}))
        self.studio.undo(dict(item='sample', dimension='likeness', seen_automatic={}))
        self.assertEqual(self.studio.export()['likeness']['sample']['decision'], 'yes')

    def test_thumb_jpeg_is_bounded_or_falls_back(self):
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        from PIL import Image as PILImage
        path = self.root / 'output.png'
        PILImage.new('RGB', (900, 1200), (30, 60, 90)).save(path)
        stat = path.stat()
        data = app.thumb_jpeg(str(path), stat.st_mtime_ns, stat.st_size, app.THUMB)
        self.assertIsNotNone(data)
        self.assertTrue(data.startswith(b'\xff\xd8'))
        with PILImage.open(io.BytesIO(data)) as image:
            self.assertLessEqual(max(image.size), app.THUMB)

    def test_thumb_falls_back_without_pillow(self):
        path = self.root / 'output.png'
        path.write_bytes(b'not a real image')
        with mock.patch.object(app, 'Image', None):
            self.assertIsNone(app.thumb_jpeg(str(path), 1, 2, 480))


if __name__ == '__main__':
    unittest.main()
