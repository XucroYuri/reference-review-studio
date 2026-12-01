import json
from pathlib import Path
import tempfile
import unittest

from tools.calibrate import calibrate, summarize, weighted_kappa

DIMENSIONS = {'pose': ('姿势与动作', 'hint')}


def make_export(pairs, likeness=None, likeness_changes=None):
    changes = []
    human = {}
    for index, (automatic, star, state) in enumerate(pairs, 1):
        item = f'item{index}'
        changes.append(dict(item=item, dimension='pose', automatic=dict(score=automatic, method='test')))
        human.setdefault(item, {})['pose'] = dict(score=star, state=state)
    return dict(schema=3, dimensions=DIMENSIONS, human=human, changes=changes,
                likeness=likeness or {}, likeness_changes=likeness_changes or [])


class CalibrationTests(unittest.TestCase):
    def test_weighted_kappa_matches_hand_calculation(self):
        pairs = [(3, 3, 'rated'), (3, 2, 'rated'), (2, 4, 'rated'), (5, 5, 'rated')]
        report = calibrate(make_export(pairs), min_pairs=2)['dimensions'][0]
        self.assertEqual(report['pairs'], 4)
        self.assertEqual(report['exact_agreement'], 0.5)
        self.assertEqual(report['within_one'], 0.75)
        self.assertEqual(report['mean_human_minus_ai'], 0.25)
        self.assertEqual(report['mae'], 0.75)
        self.assertEqual(report['weighted_kappa'], 0.5)
        self.assertEqual(report['confusion'][3][2], 1)
        self.assertEqual(report['confusion'][2][4], 1)
        mapping = {row['ai_score']: row for row in report['mapping']}
        self.assertEqual(mapping[3]['human_median'], 2.5)
        self.assertEqual(mapping[3]['samples'], 2)
        self.assertEqual(mapping[2]['human_median'], 4)
        self.assertEqual(mapping[5]['human_median'], 5)
        self.assertEqual(report['status'], 'experimental')

    def test_kappa_is_none_when_both_sides_collapse_to_one_category(self):
        matrix = [[0] * 6 for _ in range(6)]
        matrix[3][3] = 4
        self.assertIsNone(weighted_kappa(matrix))

    def test_ignores_pending_not_applicable_and_non_integer_evidence(self):
        export = make_export([(3, 3, 'rated'), (3, 2, 'rated'), (3, None, 'not_applicable'), (3, 4, 'pending')])
        export['changes'][1]['automatic'] = dict(score=None)
        export['changes'].append(dict(item='item3', dimension='pose', automatic=dict(score='3')))
        report = calibrate(export, min_pairs=2)['dimensions'][0]
        self.assertEqual(report['pairs'], 1)
        self.assertEqual(report['methods'], {'test': 1})

    def test_calibration_uses_independent_human_decisions_only(self):
        export = make_export([(4, 4, 'rated')] * 6)
        export['human']['item2']['pose']['reviewer'] = '系统'
        export['human']['item3']['pose']['note'] = '采用 AI 建议 · 旧方法'
        export['human']['item4']['pose']['source'] = 'adopted_ai'
        export['human']['item5']['pose'].update(note='采用 AI 建议', source='human')
        export['human']['item6']['pose'].update(note='', reviewer='')
        export['changes'][5]['note'] = '采用 AI 建议 · 旧方法'
        export['changes'].extend([
            dict(item='item1', dimension='pose', automatic={'score': 1}, undone_by=7),
            dict(item='item1', dimension='pose', automatic={'score': 2}, undo_of=6),
        ])
        report = calibrate(export, min_pairs=2)['dimensions'][0]
        self.assertEqual(report['pairs'], 2)
        self.assertEqual(report['exact_agreement'], 1.0)

    def test_unmigrated_export_distinguishes_proven_and_ambiguous_legacy_undos(self):
        export = make_export([])
        export['human'] = {'sample': {'pose': dict(score=2, state='rated', note='', reviewer='Original')}}
        export['changes'] = [
            dict(id=1, item='sample', dimension='pose', score=2, note='', state='rated', reviewer='Original',
                 previous_score=None, previous_note=None, previous_state=None, automatic={'score': 2}),
            dict(id=2, item='sample', dimension='pose', score=4, note='changed', state='rated', reviewer='Second',
                 previous_score=2, previous_note='', previous_state='rated', automatic={'score': 4}),
            dict(id=3, item='sample', dimension='pose', score=2, note='', state='rated', reviewer='Undoer',
                 previous_score=4, previous_note='changed', previous_state='rated', automatic={'score': 5}),
        ]
        report = calibrate(export, min_pairs=2)['dimensions'][0]
        self.assertEqual(report['pairs'], 1)
        self.assertEqual(report['exact_agreement'], 1.0)
        self.assertNotIn('undo_of', export['changes'][-1])
        export['changes'][-1]['reviewer'] = 'Original'
        self.assertEqual(calibrate(export)['dimensions'], [])

    def test_insufficient_report_marks_status_and_warnings(self):
        export = make_export([(3, 3, 'rated')])
        result = calibrate(export, min_pairs=5)
        self.assertEqual(result['dimensions'][0]['status'], 'insufficient')
        self.assertTrue(result['warnings'])

    def test_likeness_thresholds_and_exploratory_suggestion(self):
        likeness = {'a': dict(decision='yes'), 'b': dict(decision='yes'),
                    'c': dict(decision='no'), 'd': dict(decision='no')}
        changes = [dict(item='a', automatic={'face': {'score': 5}}),
                   dict(item='b', automatic={'face': {'score': 3}}),
                   dict(item='c', automatic={'face': {'score': 1}}),
                   dict(item='d', automatic={'face': {'score': 2}})]
        export = make_export([], likeness, changes)
        result = calibrate(export, min_pairs=2)
        rows = {row['threshold']: row for row in result['likeness']['thresholds']}
        self.assertEqual(rows[3]['tp'], 2)
        self.assertEqual(rows[3]['tn'], 2)
        self.assertEqual(rows[3]['balanced_accuracy'], 1.0)
        self.assertEqual(rows[2]['fp'], 1)
        self.assertEqual(result['likeness']['suggestion']['threshold'], 3)
        strict = calibrate(export, min_pairs=5)
        self.assertIsNone(strict['likeness']['suggestion'])
        self.assertEqual(strict['likeness']['status'], 'insufficient')

    def test_summary_text_mentions_the_numbers(self):
        export = make_export([(3, 3, 'rated'), (3, 2, 'rated')])
        result = calibrate(export, min_pairs=2)
        text = summarize(result)
        self.assertIn('配对 2', text)
        self.assertIn('kappa', text)

    def test_cli_writes_json(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        export_path = Path(tmp.name) / 'export.json'
        out_path = Path(tmp.name) / 'report.json'
        export_path.write_text(json.dumps(make_export([(3, 3, 'rated')]), ensure_ascii=False), encoding='utf-8')
        import tools.calibrate as module
        old = module.main
        try:
            import sys
            sys.argv = ['calibrate', str(export_path), '--out', str(out_path), '--min-pairs', '2']
            module.main()
        finally:
            module.main = old
        self.assertTrue(out_path.is_file())
        report = json.loads(out_path.read_text(encoding='utf-8'))
        self.assertEqual(report['schema'], 1)


if __name__ == '__main__':
    unittest.main()
