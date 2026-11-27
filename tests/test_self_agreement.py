import json
from pathlib import Path
import tempfile
import unittest

from tools.self_agreement import agreement, compare_rows, summarize, text

DIMENSIONS = {'pose': ('姿势与动作', 'hint')}


def rows():
    return [
        dict(item='a', dimension='pose', score=None, previous_score=None, state='rated', previous_state='rated', recheck=0),
        dict(item='a', dimension='pose', score=4, previous_score=4, state='rated', previous_state='rated', recheck=1),
        dict(item='b', dimension='pose', score=3, previous_score=4, state='rated', previous_state='rated', recheck=1),
        dict(item='c', dimension='pose', score=5, previous_score=2, state='rated', previous_state='rated', recheck=1),
        dict(item='d', dimension='pose', score=None, previous_score=2, state='not_applicable', previous_state='rated', recheck=1),
        dict(item='e', dimension='pose', score=2, previous_score=2, state='rated', previous_state='rated', recheck=0),
    ]


class SelfAgreementTests(unittest.TestCase):
    def test_agreement_math(self):
        result = agreement(compare_rows([row for row in rows() if row['recheck'] and row['state'] == 'rated']))
        self.assertEqual(result['pairs'], 3)
        self.assertEqual(result['exact_agreement'], 0.3333)
        self.assertEqual(result['within_one'], 0.6667)
        self.assertEqual(result['mean_drift'], 0.667)
        self.assertEqual(result['distribution'], {'2->5': 1, '4->3': 1, '4->4': 1})

    def test_summary_uses_only_recheck_rows(self):
        export = dict(dimensions=DIMENSIONS, changes=rows(),
                      likeness_changes=[dict(item='a', decision='no', previous_decision='yes', recheck=1),
                                        dict(item='b', decision='yes', previous_decision='yes', recheck=1),
                                        dict(item='c', decision='no', previous_decision='yes', recheck=0)])
        report = summarize(export)
        self.assertEqual(report['recheck_rows'], 6)
        self.assertEqual(report['likeness']['pairs'], 2)
        self.assertEqual(report['likeness']['exact_agreement'], 0.5)
        self.assertEqual(len(report['state_changes']), 1)
        self.assertIn('像/不像复核 2 条', text(report))

    def test_empty_export(self):
        report = summarize(dict(dimensions=DIMENSIONS, changes=[], likeness_changes=[]))
        self.assertEqual(report['recheck_rows'], 0)
        self.assertEqual(report['likeness']['pairs'], 0)

    def test_cli_writes_json(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        export_path = Path(tmp.name) / 'export.json'
        out_path = Path(tmp.name) / 'report.json'
        export_path.write_text(json.dumps(dict(dimensions=DIMENSIONS, changes=rows(), likeness_changes=[])), encoding='utf-8')
        import sys
        import tools.self_agreement as module
        sys.argv = ['self_agreement', str(export_path), '--out', str(out_path)]
        module.main()
        self.assertTrue(out_path.is_file())


if __name__ == '__main__':
    unittest.main()
