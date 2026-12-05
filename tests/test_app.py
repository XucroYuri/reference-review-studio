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

    def test_default_project_resumes_demo_or_opens_existing_manifest(self):
        directory = self.root / 'checkout'
        directory.mkdir()
        demo = app.default_project(directory)
        demo_db = Studio(demo)
        demo_db.preference(dict(item='demo:01', level=1))
        self.assertEqual(Studio(app.default_project(directory)).export()['preference']['demo:01']['level'], 1)
        review = directory / '.local' / 'review'
        review.mkdir()
        (review / 'project.json').write_text('{"items": []}')
        self.assertEqual(app.default_project(directory), review)
        self.assertEqual(app.default_project(self.root), self.root)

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

    def write_legacy_pose_history(self, last_actor, owner):
        with sqlite3.connect(self.studio.db) as conn:
            conn.executescript("""
                DROP TABLE ratings;
                DROP TABLE changes;
                CREATE TABLE ratings (item TEXT, dimension TEXT, score INTEGER, note TEXT NOT NULL,
                    state TEXT NOT NULL, updated TEXT DEFAULT CURRENT_TIMESTAMP, reviewer TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (item, dimension));
                CREATE TABLE changes (id INTEGER PRIMARY KEY, item TEXT, dimension TEXT, score INTEGER,
                    note TEXT, state TEXT, previous_score INTEGER, previous_note TEXT, previous_state TEXT,
                    automatic TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP, reviewer TEXT NOT NULL DEFAULT '',
                    recheck INTEGER NOT NULL DEFAULT 0);
            """)
            conn.execute("INSERT INTO ratings(item,dimension,score,note,state,reviewer,updated) "
                         "VALUES('sample','pose',2,'first','rated',?,'2026-01-01 12:00:00')", (owner,))
            conn.executemany("""INSERT INTO changes(item,dimension,score,note,state,previous_score,previous_note,
                                previous_state,automatic,reviewer,updated)
                                VALUES('sample','pose',?,?,?,?,?,?,?,?,'2026-01-01 12:00:00')""", [
                (2, 'first', 'rated', None, None, None, '{"score":2}', 'First'),
                (4, 'second', 'rated', 2, 'first', 'rated', '{"score":4}', 'Second'),
                (2, 'first', 'rated', 4, 'second', 'rated', '{"score":5}', last_actor),
            ])

    def test_legacy_undo_migration_reuses_original_evidence_and_never_reapplies_rating(self):
        from tools.calibrate import pairs_for
        from tools.project_report import report
        self.write_legacy_pose_history(last_actor='Undoer', owner='First')
        self.assertEqual(report(self.root)['calibration_pairs'], {'pose': 1})
        studio = Studio(self.root)
        exported = studio.export()
        first, canceled, undo = exported['changes']
        self.assertEqual((canceled['undone_by'], undo['undo_of']), (undo['id'], canceled['id']))
        self.assertEqual(undo['automatic'], {'score': 5})
        self.assertEqual(undo['reviewer'], 'Undoer')
        self.assertEqual(pairs_for(exported)['pose'], [('sample', 2, 2, '')])
        self.assertEqual(Studio(self.root).undo(dict(item='sample', dimension='pose'))['rows'], {'pose': None})
        self.assertNotIn('sample', studio.ratings())

    def test_legacy_roundtrip_keeps_unprovable_undo_ambiguous_but_preserves_new_undo(self):
        from tools.calibrate import pairs_for
        self.write_legacy_pose_history(last_actor='First', owner='First')
        studio = Studio(self.root)
        baseline = studio.ratings()
        self.assertFalse(pairs_for(studio.export()))
        with self.assertRaisesRegex(app.ReviewConflict, '旧记录'):
            studio.undo(dict(item='sample', dimension='pose'))
        self.assertEqual(studio.ratings(), baseline)
        saved = studio.feedback(dict(item='sample', dimension='pose', score=3))
        studio.undo(dict(item='sample', undo_id=saved['undo_id']))
        self.assertEqual(studio.ratings(), baseline)
        self.assertFalse(pairs_for(studio.export()))

    def test_legacy_manual_return_to_earlier_score_keeps_the_independent_evidence(self):
        from tools.calibrate import pairs_for
        self.write_legacy_pose_history(last_actor='Third', owner='Third')
        studio = Studio(self.root)
        self.assertEqual(pairs_for(studio.export())['pose'], [('sample', 5, 2, '')])
        saved = studio.feedback(dict(item='sample', dimension='pose', score=3))
        studio.undo(dict(item='sample', undo_id=saved['undo_id']))
        self.assertEqual(pairs_for(studio.export())['pose'], [('sample', 5, 2, '')])
        restored = studio.undo(dict(item='sample', dimension='pose'))
        self.assertEqual((restored['score'], restored['reviewer']), (4, 'Second'))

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

    def test_composite_preference_undo_restores_prior_rows_and_reviewer(self):
        (self.root / 'auto.json').write_text(json.dumps({'sample': {
            'face': {'score': 4}, 'pose': {'score': 3}, 'expression': {'score': 2},
            'wardrobe': {'score': 0}, 'scene': {'score': 8}, 'artifacts': {'score': 5},
        }}), encoding='utf-8')
        self.studio.feedback(dict(item='sample', dimension='face', score=2, note=app.SYSTEM_NOTE, reviewer='系统'))
        self.studio.feedback(dict(item='sample', dimension='pose', score=0, note='Human zero', reviewer=''))
        self.studio.feedback(dict(item='sample', dimension='expression', score=None, state='not_applicable',
                                  note='Not visible', reviewer='Lin'))
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, note='Legacy judgment', reviewer='Old'))
        prior = self.studio.ratings()['sample']
        result = self.studio.preference(dict(item='sample', level=2, reviewer='New', autofill=True))
        self.assertEqual(set(result['rows']), {'preference', 'likeness', 'aesthetic', 'face', 'wardrobe'})
        self.assertEqual(result['rows']['face']['score'], 4)
        self.assertEqual(result['rows']['wardrobe']['score'], 0)
        self.assertEqual(result['rows']['likeness'], prior['likeness'])
        amended = self.studio.preference(dict(item='sample', level=2, reviewer='New', reason='显老'))
        self.assertEqual(amended['written'], ['preference', 'aesthetic'])
        studio = Studio(self.root)
        studio.undo(dict(item='sample', undo_id=amended['undo_id'], reviewer='Undo'))
        restored = studio.undo(dict(item='sample', undo_id=result['undo_id'], reviewer='Undo'))
        self.assertEqual(restored['rows'], {
            'preference': None, 'aesthetic': None, 'face': prior['face'], 'wardrobe': None})
        self.assertEqual(studio.ratings()['sample'], prior)

    def test_explicit_preference_clear_is_repeatable_and_reversible(self):
        with self.assertRaises(ValueError):
            self.studio.preference(dict(item='sample', autofill=True))
        self.studio.feedback(dict(item='sample', dimension='likeness', score=1, note='Legacy', reviewer='Lin'))
        self.studio.feedback(dict(item='sample', dimension='pose', score=None, reviewer='', note='Review later'))
        previous = self.studio.ratings()['sample']
        cleared = self.studio.preference(dict(item='sample', level=None, reviewer='New', autofill=True))
        again = self.studio.preference(dict(item='sample', level=None))
        self.assertEqual(cleared['rows'], dict(preference=None, likeness=None, aesthetic=None))
        self.assertEqual(again['rows'], cleared['rows'])
        self.assertIsNone(again['undo_id'])
        self.assertEqual(self.studio.ratings()['sample'], {'pose': previous['pose']})
        self.studio.undo(dict(item='sample', undo_id=cleared['undo_id'], reviewer='New'))
        self.assertEqual(self.studio.ratings()['sample'], previous)

    def test_preference_and_undo_are_atomic_on_failure_and_conflict(self):
        with sqlite3.connect(self.studio.db) as conn:
            conn.execute("CREATE TRIGGER fail_fill BEFORE INSERT ON ratings WHEN NEW.dimension='pose' "
                         "BEGIN SELECT RAISE(ABORT,'injected write failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.studio.preference(dict(item='sample', level=1, autofill=True))
        self.assertEqual(self.studio.ratings(), {})
        self.assertEqual(self.studio.export()['changes'], [])
        with sqlite3.connect(self.studio.db) as conn:
            conn.execute('DROP TRIGGER fail_fill')
        original = self.studio.preference(dict(item='sample', level=1, autofill=True, reviewer='Lin'))
        # Even a byte-for-byte equivalent later API edit owns that dimension until it is undone.
        newer = self.studio.preference(dict(item='sample', level=1, reviewer='Lin'))
        prior = self.studio.export()
        with self.assertRaises(app.ReviewConflict):
            self.studio.undo(dict(item='sample', undo_id=original['undo_id']))
        self.assertEqual(self.studio.export(), prior)
        self.studio.undo(dict(item='sample', undo_id=newer['undo_id']))
        self.studio.undo(dict(item='sample', undo_id=original['undo_id']))
        self.assertEqual(self.studio.ratings(), {})

    def test_blind_recheck_requires_an_overall_vote_and_undo_reopens_it(self):
        from tools.self_agreement import summarize as agreement
        for first, second, likes in ((1, 1, 'yes'), (1, 2, 'yes'), (1, 3, 'pending'), (3, 3, 'pending')):
            with self.subTest(first=first, second=second):
                studio = Studio(self.root, recheck_rate=1.0)
                initially = studio.preference(dict(item='sample', level=first))
                self.assertTrue(initially['recheck'])
                rating = studio.feedback(dict(item='sample', dimension='wardrobe', score=2, recheck=True))
                self.assertTrue(rating['saved'])
                self.assertTrue(rating['recheck'])
                self.assertTrue(studio.items_payload()[0]['recheck'])
                checked = studio.preference(dict(item='sample', level=second, recheck=True, autofill=True))
                self.assertFalse(checked['recheck'])
                self.assertNotIn('pose', checked['rows'])
                export = studio.export()
                self.assertEqual(export['likeness_changes'][-1]['decision'], likes)
                self.assertEqual(export['likeness_changes'][-1]['recheck'], 1)
                self.assertEqual(export['preference']['sample']['level'], second)
                self.assertEqual(agreement(export)['likeness']['pairs'], 1)
                restored = studio.undo(dict(item='sample', undo_id=checked['undo_id']))
                self.assertTrue(restored['recheck'])
                self.assertEqual(agreement(studio.export())['likeness']['pairs'], 0)
                studio.undo(dict(item='sample', undo_id=rating['undo_id']))
                studio.undo(dict(item='sample', undo_id=initially['undo_id']))

    def test_request_id_replays_current_rows_without_repeating_blind_vote(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        studio = Studio(self.root, recheck_rate=1)
        studio.preference(dict(item='sample', level=1))
        command = dict(item='sample', level=3, reviewer='Lin', recheck=True, request_id='one-blind-vote')
        barrier = Barrier(2)

        def submit():
            barrier.wait()
            return studio.preference(command)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            responses = [future.result(timeout=5) for future in futures]
        self.assertEqual(responses[0]['undo_id'], responses[1]['undo_id'])
        self.assertTrue(responses[0]['undo_id'])
        self.assertEqual(sum(bool(row.get('replayed')) for row in responses), 1)
        self.assertEqual(sum(row['recheck'] for row in studio.export()['likeness_changes']), 1)
        with self.assertRaises(app.ReviewConflict):
            studio.preference(dict(command, level=2))
        studio = Studio(self.root, recheck_rate=1)
        newer = studio.preference(dict(item='sample', level=5))
        replay = studio.preference(command)
        self.assertEqual(replay['rows']['preference']['score'], 5)
        self.assertIsNone(replay['undo_id'])
        self.assertFalse(replay['recheck'])
        studio.undo(dict(item='sample', undo_id=newer['undo_id']))
        self.assertEqual(studio.preference(command)['undo_id'], responses[0]['undo_id'])

    def test_rating_and_composite_undo_receipts_survive_lost_responses(self):
        command = dict(item='sample', dimension='pose', score=1, reviewer='Lin',
                       seen_automatic=self.auto, request_id='dim-request')
        saved = self.studio.feedback(command)
        (self.root / 'auto.json').write_text('{}')
        replay = self.studio.feedback(command)
        self.assertEqual(replay['undo_id'], saved['undo_id'])
        self.assertTrue(replay['saved'])
        self.assertEqual(len(self.studio.export()['changes']), 1)
        undo = dict(item='sample', undo_id=saved['undo_id'], request_id='undo-request')
        with self.assertRaises(app.ReviewConflict):
            self.studio.undo(dict(undo, request_id='dim-request'))
        undone = self.studio.undo(undo)
        again = self.studio.undo(undo)
        self.assertEqual(again['rows'], undone['rows'])
        self.assertTrue(again['replayed'])
        self.assertIsNone(self.studio.feedback(command)['undo_id'])
        self.assertEqual(len(self.studio.export()['changes']), 2)
        self.studio.feedback(dict(item='sample', dimension='pose', score=5))
        self.assertEqual(self.studio.undo(undo)['rows']['pose']['score'], 5)
        self.assertEqual(len(self.studio.export()['changes']), 3)

    def test_same_item_id_in_another_project_rejects_stale_window_commands(self):
        other = self.root.parent / 'other'
        other.mkdir()
        (other / 'project.json').write_bytes((self.root / 'project.json').read_bytes())
        replacement = Studio(other)
        for action, fields in [('preference', {'level': 2}), ('feedback', {'dimension': 'pose', 'score': 4}),
                               ('undo', {'undo_id': 'previous'}), ('autofill', {}), ('aesthetic', {'reason': '显老'})]:
            with self.subTest(action=action), self.assertRaises(app.ReviewConflict):
                getattr(replacement, action)(dict(item='sample', project_key=self.studio.project_key, **fields))
        self.assertEqual(replacement.ratings(), {})
        self.assertEqual(replacement.export()['changes'], [])
        self.assertEqual(self.studio.preference(dict(item='sample', level=1, project_key=self.studio.project_key))['level'], 1)

    def test_reason_edit_preserves_independent_judgments_and_undo(self):
        for decision in (None, 0, 1):
            for reason in app.AESTHETIC_REASONS[:-1]:
                with self.subTest(decision=decision, reason=reason):
                    initial = self.studio.preference(dict(item='sample', level=2))
                    self.studio.feedback(dict(item='sample', dimension='likeness', score=decision))
                    before = self.studio.ratings()
                    command = dict(item='sample', level=2, reason=reason, reason_for='', reason_revision=initial['reason_revision'],
                                   request_id=f'reason:{decision}:{reason}')
                    saved = self.studio.preference(command)
                    self.assertEqual(self.studio.preference(command)['undo_id'], saved['undo_id'])
                    self.assertEqual(set(saved['written']), {'preference', 'aesthetic'})
                    self.assertEqual(saved['likeness'], before['sample']['likeness'])
                    self.studio.undo(dict(item='sample', undo_id=saved['undo_id']))
                    self.assertEqual(self.studio.ratings(), before)

    def test_reason_edits_leave_independently_edited_aesthetic_rows_intact(self):
        for score in (None, 0, 1):
            with self.subTest(score=score):
                saved = self.studio.preference(dict(item='sample', level=2))
                self.studio.feedback(dict(item='sample', dimension='aesthetic', score=score, note='独立记录'))
                command = dict(item='sample', level=2, reason='其他', reason_for='', reason_revision=saved['reason_revision'])
                with self.assertRaises(app.ReasonConflict) as conflict:
                    self.studio.preference(command)
                latest = conflict.exception.result
                result = self.studio.preference(dict(command, reason_revision=latest['reason_revision']))
                self.assertEqual(result['written'], ['preference'])
                self.assertEqual(result['aesthetic'], latest['rows']['aesthetic'])

    def test_stale_reason_never_changes_another_review(self):
        for level in (None, 1, 2, 3, 4, 5):
            with self.subTest(level=level):
                initial = self.studio.preference(dict(item='sample', level=2))
                self.studio.preference(dict(item='sample', level=level, reason=''))
                before = self.studio.export()
                with self.assertRaises(app.ReasonConflict):
                    self.studio.preference(dict(item='sample', level=2, reason='显老', reason_for='',
                                                reason_revision=initial['reason_revision']))
                self.assertEqual(self.studio.export(), before)

    def test_evidence_observes_replacement_rewrite_deletion_and_invalid_data(self):
        import os
        path = self.root / 'auto.json'
        initial = path.stat()
        for score, method in enumerate(('rewrite', 'replace', 'rewrite', 'replace', 'rewrite', 'replace')):
            with self.subTest(method=method, score=score):
                changed = json.dumps({'sample': {'pose': {**self.auto, 'score': score}}})
                if method == 'replace':
                    next_file = path.with_suffix('.next')
                    next_file.write_text(changed, encoding='utf-8')
                    os.utime(next_file, ns=(initial.st_atime_ns, initial.st_mtime_ns))
                    next_file.replace(path)
                else:
                    path.write_text(changed, encoding='utf-8')
                self.assertEqual(self.studio.item_evidence('sample')['pose']['score'], score)
                self.assertEqual(self.studio.item_evidence('sample')['pose']['score'], score)
        path.write_text('{', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.studio.item_evidence('sample')
        path.unlink()
        self.assertEqual(self.studio.automatic(), {})
        path.write_text(json.dumps({'sample': {'pose': self.auto}, 'removed': {'face': self.auto}}))
        self.assertEqual(self.studio.export()['automatic'], {'sample': {'pose': self.auto}})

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
