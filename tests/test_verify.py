import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.verify_dataset import verify


def make_dataset(root):
    images = root / 'images'
    images.mkdir(parents=True)
    (root / 'lists').mkdir()
    rows = []
    for index, (sample_id, split, group) in enumerate((('a', 'train', 'generated|r|b'), ('b', 'val', 'real|album'))):
        path = images / f'0000{index}_{split}.png'
        path.write_bytes(f'image-{index}'.encode())
        text = images / f'0000{index}_{split}.txt'
        text.write_text(f'caption {index}\n', encoding='utf-8')
        rows.append(dict(id=sample_id, split=split, source='generated' if index == 0 else 'real', role='r',
                         group=group, path=f'images/{path.name}', sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         bytes=path.stat().st_size, caption=f'caption {index}'))
    (root / 'manifest.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
    for split in ('train', 'val'):
        (root / 'lists' / f'{split}.txt').write_text(
            ''.join(row['path'] + '\n' for row in rows if row['split'] == split), encoding='utf-8')
    (root / 'summary.json').write_text(json.dumps(dict(counts={'train': 1, 'val': 1}, skipped_count=0)), encoding='utf-8')
    (root / 'skipped.jsonl').write_text('{"reason": "likeness_pending"}\n{"reason": "likeness_no"}\n', encoding='utf-8')
    return rows


class VerifyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'dataset'
        self.rows = make_dataset(self.root)

    def test_valid_dataset_passes(self):
        report = verify(self.root)
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['counts'], {'manifest': 2, 'train': 1, 'val': 1})

    def test_tampered_file_is_detected(self):
        (self.root / self.rows[0]['path']).write_bytes(b'changed')
        self.assertTrue(any('sha256' in error or '字节数' in error for error in verify(self.root)['errors']))

    def test_group_split_across_both_sides_is_detected(self):
        self.rows[1]['group'] = self.rows[0]['group']
        (self.root / 'manifest.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in self.rows), encoding='utf-8')
        self.assertTrue(any('组' in error for error in verify(self.root)['errors']))

    def test_duplicate_content_and_missing_list_entry_are_detected(self):
        import shutil
        shutil.copyfile(self.root / self.rows[0]['path'], self.root / self.rows[1]['path'])
        self.rows[1]['sha256'] = self.rows[0]['sha256']
        self.rows[1]['bytes'] = self.rows[0]['bytes']
        (self.root / 'manifest.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in self.rows), encoding='utf-8')
        (self.root / 'lists' / 'val.txt').write_text('', encoding='utf-8')
        errors = verify(self.root)['errors']
        self.assertTrue(any('重复' in error for error in errors))
        self.assertTrue(any('lists/val.txt' in error for error in errors))

    def test_summary_and_caption_mismatches(self):
        (self.root / 'summary.json').write_text(json.dumps({'counts': {'train': 2, 'val': 1}}), encoding='utf-8')
        (self.root / 'images' / '00000_train.txt').write_text('wrong caption\n', encoding='utf-8')
        report = verify(self.root)
        self.assertTrue(any('summary counts' in error for error in report['errors']))
        self.assertTrue(any('字幕文件与清单不一致' in warning for warning in report['warnings']))

    def test_display_dimensions_honor_exif_orientation(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow is not installed')
        row = self.rows[0]
        path = self.root / row['path']
        exif = Image.Exif()
        exif[274] = 6
        Image.new('RGB', (24, 12)).save(path, format='JPEG', exif=exif)
        row.update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size, width=12, height=24)
        (self.root / 'manifest.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in self.rows), encoding='utf-8')
        self.assertEqual(verify(self.root)['errors'], [])

    def test_missing_manifest_is_reported(self):
        (self.root / 'manifest.jsonl').unlink()
        self.assertEqual(verify(self.root)['errors'], ['缺少 manifest.jsonl'])


if __name__ == '__main__':
    unittest.main()
