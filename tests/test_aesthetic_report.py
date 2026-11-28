import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tools.aesthetic_report import report, text


class AestheticReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()
        items = [dict(id='a', batch='pilot', role='anran', image='a.png'),
                 dict(id='b', batch='pilot', role='anran', image='b.png'),
                 dict(id='c', batch='other', role='yome', image='c.png')]
        (self.root / 'project.json').write_text(json.dumps({'title': 'Demo', 'items': items}), encoding='utf-8')
        with sqlite3.connect(self.root / 'reviews.sqlite3') as conn:
            conn.executescript('''CREATE TABLE ratings (
                item TEXT, dimension TEXT, score INTEGER, note TEXT NOT NULL, state TEXT NOT NULL,
                reviewer TEXT NOT NULL DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (item, dimension));''')
            conn.executemany('INSERT INTO ratings(item,dimension,score,note,state,reviewer) VALUES(?,?,?,?,?,?)', [
                ('a', 'likeness', 1, '', 'rated', ''), ('a', 'aesthetic', 0, '显老', 'rated', '小林'),
                ('a', 'preference', 2, '显老', 'rated', '小林'),
                ('b', 'likeness', 1, '', 'rated', ''), ('b', 'aesthetic', 1, '', 'rated', ''),
                ('c', 'likeness', 0, '', 'rated', '')])

    def test_report_counts_reasons_and_rate(self):
        result = report(self.root)
        self.assertEqual(result['items'], 3)
        self.assertEqual(result['judged'], 3)
        self.assertEqual(result['likeness_yes'], 2)
        self.assertEqual(result['labels'], 2)
        self.assertEqual(result['disliked'], 1)
        self.assertEqual(result['acceptable'], 1)
        self.assertEqual(result['dislike_rate'], 0.5)
        self.assertEqual(result['reasons'], {'显老': 1})
        self.assertEqual(result['batches'], {'pilot': 1})
        self.assertEqual(result['preference_levels'], {2: 1})
        self.assertEqual(result['disliked_items'][0]['id'], 'a')
        self.assertIn('审美不喜欢：1 条', text(result))
        self.assertIn('显老 1', text(result))

    def test_empty_labels(self):
        (self.root / 'reviews.sqlite3').unlink()
        result = report(self.root)
        self.assertEqual(result['labels'], 0)
        self.assertIsNone(result['dislike_rate'])
        self.assertIn('还没有审美标签', text(result))


if __name__ == '__main__':
    unittest.main()
