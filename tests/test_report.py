import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tools.project_report import report, text


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()
        items = [dict(id='a', batch='batch1', image='a.png'), dict(id='b', batch='batch2', image='b.png')]
        (self.root / 'project.json').write_text(json.dumps(dict(title='Demo', items=items)), encoding='utf-8')
        (self.root / 'auto.json').write_text(json.dumps({
            'a': {'pose': {'score': 4}}, 'b': {'pose': {'score': None}}}), encoding='utf-8')
        with sqlite3.connect(self.root / 'reviews.sqlite3') as conn:
            conn.executescript('''CREATE TABLE ratings (item TEXT, dimension TEXT, score INTEGER, note TEXT NOT NULL,
                    state TEXT NOT NULL, reviewer TEXT NOT NULL DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (item, dimension));
                CREATE TABLE changes (id INTEGER PRIMARY KEY, item TEXT, dimension TEXT, score INTEGER, note TEXT,
                    state TEXT, previous_score INTEGER, previous_note TEXT, previous_state TEXT, automatic TEXT,
                    reviewer TEXT NOT NULL DEFAULT '', recheck INTEGER NOT NULL DEFAULT 0,
                    updated TEXT DEFAULT CURRENT_TIMESTAMP);''')
            conn.executemany('INSERT INTO ratings(item,dimension,score,note,state) VALUES(?,?,?,?,?)', [
                ('a', 'likeness', 1, '', 'rated'), ('a', 'artifacts', 4, '', 'rated'), ('a', 'pose', 3, '', 'rated'),
                ('b', 'likeness', 0, '', 'rated'), ('b', 'pose', 5, '', 'rated')])
            conn.executemany('INSERT INTO changes(item,dimension,score,previous_score,state,previous_state,automatic,recheck) VALUES(?,?,?,?,?,?,?,?)', [
                ('a', 'pose', 3, None, 'rated', None, json.dumps({'score': 4}), 0),
                ('a', 'artifacts', 4, None, 'rated', None, None, 0),
                ('a', 'likeness', 1, None, 'rated', None, json.dumps({}), 0),
                ('a', 'likeness', 0, 1, 'rated', 'rated', None, 1),
            ])
        self.root_auto = self.root

    def test_report_counts_gate_coverage_and_pairs(self):
        result = report(self.root, min_scores={'artifacts': 3})
        self.assertEqual(result['items'], 2)
        self.assertEqual(result['judged'], 2)
        self.assertEqual(result['likeness_yes'], 1)
        self.assertEqual(result['gate']['pass_gate'], 1)
        self.assertEqual(result['batches']['batch1']['evidence'], 1)
        self.assertEqual(result['batches']['batch2']['evidence'], 1)
        self.assertIn('batch1 判断 1/1，证据 1/1', text(result))
        self.assertIn('pose 证据 2（可评分 1）', text(result))
        self.assertEqual(result['coverage']['pose']['items'], 2)
        self.assertEqual(result['coverage']['pose']['scored'], 1)
        self.assertEqual(result['calibration_pairs'].get('pose'), 1)
        self.assertEqual(result['recheck']['rows'], 1)
        self.assertEqual(result['recheck']['flipped_items'], ['a'])
        self.assertTrue(any('翻转' in warning for warning in result['warnings']))
        self.assertIn('批次进度', text(result))

    def test_missing_database_is_tolerated(self):
        (self.root / 'reviews.sqlite3').unlink()
        result = report(self.root)
        self.assertEqual(result['judged'], 0)
        self.assertTrue(any('还没有任何整体判断' in warning for warning in result['warnings']))

    def test_aesthetic_dislike_is_reported_outside_similarity_dimensions(self):
        with sqlite3.connect(self.root / 'reviews.sqlite3') as conn:
            conn.execute("INSERT OR REPLACE INTO ratings(item,dimension,score,note,state,reviewer) "
                         "VALUES('a','aesthetic',0,'显老','rated','小林')")
        result = report(self.root)
        self.assertEqual(result['aesthetic']['total'], 1)
        self.assertEqual(result['aesthetic']['reasons'], {'显老': 1})
        self.assertNotIn('aesthetic', result['dimension_rated'])
        self.assertEqual(result['aesthetic']['items'][0]['id'], 'a')
        self.assertIn('审美不喜欢：1 条', text(result))

    def test_system_defaults_are_visible_and_not_used_for_calibration(self):
        with sqlite3.connect(self.root / 'reviews.sqlite3') as conn:
            conn.execute("UPDATE ratings SET reviewer='系统' WHERE item='a' AND dimension IN ('pose','artifacts')")
        result = report(self.root, min_scores={'artifacts': 3})
        self.assertEqual(result['system_rated'].get('pose'), 1)
        self.assertEqual(result['system_rated'].get('artifacts'), 1)
        self.assertEqual(result['gate']['system_default_items'], 1)
        self.assertIsNone(result['calibration_pairs'].get('pose'))
        self.assertTrue(any('系统默认分' in warning for warning in result['warnings']))
        self.assertIn('系统默认分', text(result))

    def test_custom_floor_changes_gate(self):
        result = report(self.root, min_scores={'artifacts': 5})
        self.assertEqual(result['gate']['pass_gate'], 0)


if __name__ == '__main__':
    unittest.main()
