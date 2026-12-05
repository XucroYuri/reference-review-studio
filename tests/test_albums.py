import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import app
from albums import Albums, REASONS, square_crop
from examples.make_demo import picture


class CropTests(unittest.TestCase):
    def test_square_is_inside_image_and_keeps_head_margin(self):
        box, clipped = square_crop(1000, 1600, [420, 380, 540, 500])
        self.assertFalse(clipped)
        x, y, side = box
        self.assertEqual(side, 282)
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + side, 1000)
        self.assertLessEqual(y + side, 1600)
        self.assertLess(y, 380)

    def test_narrow_portrait_does_not_overflow(self):
        box, clipped = square_crop(300, 900, [120, 100, 180, 170])
        x, y, side = box
        self.assertLessEqual(side, 300)
        self.assertLessEqual(x + side, 300)
        self.assertLessEqual(y + side, 900)
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertIn(clipped, (True, False))

    def test_head_near_top_edge_reports_clipping(self):
        _, clipped = square_crop(800, 800, [360, 20, 440, 120])
        self.assertTrue(clipped)

    def test_face_at_image_bottom_is_clamped(self):
        x, y, side = square_crop(600, 600, [280, 540, 320, 590])[0]
        self.assertLessEqual(y + side, 600)
        for reason in REASONS.values():
            self.assertTrue(reason)

    def make_albums(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name) / 'project'
        project.mkdir()
        gallery = Path(tmp.name) / 'gallery'
        gallery.mkdir()
        picture(gallery / 'photo.png', 0, False, (72, 94, 115))
        picture(gallery / 'other.png', 11, True, (38, 116, 108))
        gallery = gallery.resolve()
        albums = Albums(project, [gallery])
        library = hashlib.sha256(os.fsencode(gallery.resolve())).hexdigest()[:24]
        with albums.connect() as conn:
            conn.execute('INSERT OR IGNORE INTO libraries VALUES(?,?,?)', (library, str(gallery), gallery.name))
            for name, picks in (('photo.png', (1, 1)), ('other.png', (1, 0))):
                stat = (gallery / name).stat()
                conn.execute('''INSERT INTO photos(library,relative,album,modified,size,token,indexed,width,height,box,reason,sharpness,crop_pick,full_pick)
                    VALUES(?,?,?,?,?,?,1,240,300,?, '', 80,?,?)''',
                    (library, name, 'albumA', stat.st_mtime_ns, stat.st_size, 'jobtoken',
                     json.dumps([40, 40, 160]), *picks))
        return albums, gallery, library

    def test_export_scope_and_crop_source_revision(self):
        albums, _, library = self.make_albums()
        row = albums.page(library, 'albumA', 0, False)['items'][0]
        version = row['media_version']
        self.assertEqual(row['auto_box'], row['box'])
        self.assertFalse(row['manual_crop'])
        albums.choose(dict(id=row['id'], visibility='hide', box=[10, 10, 120], media_version=version))
        folded = albums.page(library, 'albumA', 0, True)['items'][0]
        self.assertTrue(folded['manual_crop'])
        self.assertEqual(folded['auto_box'], [40, 40, 160])
        self.assertEqual(folded['box'], [10, 10, 120])
        with self.assertRaisesRegex(FileNotFoundError, '方裁已变化'):
            albums.preview(row['id'], 'crop', requested_version=version, requested_box=[40, 40, 160])
        self.assertTrue(albums.preview(row['id'], 'crop', requested_version=version, requested_box=[10, 10, 120]))
        totals = albums.album_list(library)[0]
        self.assertEqual((totals['picked'], totals['crop_picked'], totals['full_picked'], totals['folded_picked']), (2, 2, 1, 1))
        with self.assertRaisesRegex(ValueError, '其他页面更新'):
            albums.choose(dict(id=row['id'], box=[5, 5, 120], media_version=version,
                               expected_crop=dict(manual=False, box=[40, 40, 160])))
        with self.assertRaisesRegex(ValueError, '原图已更新'):
            albums.choose(dict(id=row['id'], box=[0, 0, 20], media_version='stale'))

    def test_crop_receipt_is_atomic_and_rejects_reuse_and_stale_replay(self):
        albums, _, library = self.make_albums()
        row = albums.page(library, 'albumA', 0, False)['items'][0]
        patch = dict(id=row['id'], request_id='stable-retry', media_version=row['media_version'],
                     expected_crop=dict(manual=False, box=row['box']), box=[10, 10, 120])
        self.assertEqual(albums.choose(patch), {'saved': True, 'replayed': False})
        self.assertEqual(albums.choose(patch), {'saved': True, 'replayed': True})
        self.assertEqual(albums.choose({**patch, 'project_key': albums.project_key}), {'saved': True, 'replayed': True})
        with self.assertRaisesRegex(ValueError, '切换项目'):
            albums.choose({**patch, 'project_key': 'different-project'})
        with self.assertRaisesRegex(ValueError, '重试标识'):
            albums.choose({**patch, 'box': [11, 10, 120]})
        albums.choose(dict(id=row['id'], box=[12, 10, 120]))
        with self.assertRaisesRegex(ValueError, '其他页面更新'):
            albums.choose(patch)
        self.assertEqual(albums.page(library, 'albumA', 0, False)['items'][0]['box'], [12, 10, 120])

    def test_visibility_receipt_preserves_the_predecessor_and_unrelated_edits(self):
        albums, _, library = self.make_albums()
        original = albums.page(library, 'albumA', 0, False)['items'][0]
        key = original['id']
        states = ('auto', 'show', 'hide')
        for before in states:
            for after in (state for state in states if state != before):
                with self.subTest(before=before, after=after):
                    albums.choose(dict(id=key, visibility=before))
                    request = dict(id=key, media_version=original['media_version'], expected_visibility=before,
                                   visibility=after, request_id=f'move-{before}-{after}')
                    self.assertFalse(albums.choose(request)['replayed'])
                    albums.choose(dict(id=key, note='另一个编辑'))
                    self.assertTrue(albums.choose(request)['replayed'])
                    undo = dict(request, visibility=before, expected_visibility=after,
                                request_id=f'undo-{before}-{after}')
                    competing, = set(states) - {before, after}
                    albums.choose(dict(id=key, visibility=competing))
                    for rejected in (request, undo):
                        with self.assertRaisesRegex(ValueError, '折叠状态'):
                            albums.choose(rejected)
                    self.assertEqual(albums.row(key)['visibility'], competing)
                    albums.choose(dict(id=key, visibility=after))
                    self.assertFalse(albums.choose(undo)['replayed'])
                    self.assertTrue(albums.choose(undo)['replayed'])
                    row = albums.row(key)
                    self.assertEqual(row['visibility'], before)
                    self.assertEqual(row['note'], '另一个编辑')
                    self.assertEqual((row['crop_pick'], row['full_pick']), (original['crop_pick'], original['full_pick']))

    def test_export_manifest_carries_hashes_and_summary(self):
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        albums, gallery, library = self.make_albums()
        albums.export('job1', library, gallery)
        destination = albums.export_root / 'dataset-job1'
        records = [json.loads(line) for line in (destination / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(len(records), 2)
        photo = next(r for r in records if r['source'] == 'photo.png')
        other = next(r for r in records if r['source'] == 'other.png')
        source_hash = hashlib.sha256((gallery / 'photo.png').read_bytes()).hexdigest()
        self.assertEqual(photo['source_sha256'], source_hash)
        self.assertEqual(photo['width'], 240)
        self.assertEqual(photo['crop'], [40, 40, 160])
        self.assertTrue(photo['override'] is False)
        crop = destination / photo['output_crop']
        self.assertEqual(photo['output_crop_sha256'], hashlib.sha256(crop.read_bytes()).hexdigest())
        original = destination / photo['output_original']
        self.assertEqual(photo['output_original_sha256'], source_hash)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), source_hash)
        self.assertIsNone(other['output_original'])
        summary = json.loads((destination / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(summary['selected'], 2)
        self.assertEqual(summary['crops'], 2)
        self.assertEqual(summary['originals'], 1)
        self.assertEqual(summary['schema'], 2)

    def test_export_does_not_publish_when_selection_changes_during_copy(self):
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        albums, gallery, library = self.make_albums()
        from PIL import Image
        original_open = Image.open
        changed = False
        def edit_during_copy(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                row = albums.page(library, 'albumA', 0, False)['items'][0]
                albums.choose(dict(id=row['id'], box=[10, 10, 120]))
            return original_open(*args, **kwargs)
        with patch.object(Image, 'open', side_effect=edit_during_copy):
            with self.assertRaisesRegex(ValueError, '导出期间选择或方裁发生变化'):
                albums.export('job-race', library, gallery)
        self.assertFalse((albums.export_root / 'dataset-job-race').exists())
        self.assertFalse((albums.export_root / '.partial-job-race').exists())

    def test_export_rejects_same_metadata_content_replacement(self):
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        albums, gallery, library = self.make_albums()
        from PIL import Image
        original_open = Image.open
        changed = False
        def replace_during_copy(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                path = gallery / 'other.png'
                stat = path.stat()
                data = path.read_bytes()
                path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            return original_open(*args, **kwargs)
        with patch.object(Image, 'open', side_effect=replace_during_copy):
            with self.assertRaisesRegex(ValueError, '导出期间原图发生变化'):
                albums.export('job-content-race', library, gallery)
        self.assertFalse((albums.export_root / 'dataset-job-content-race').exists())

    def test_export_aborts_when_a_source_changed(self):
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        albums, gallery, library = self.make_albums()
        picture(gallery / 'photo.png', 5, True, (10, 10, 10))
        with self.assertRaises(ValueError):
            albums.export('job2', library, gallery)
        self.assertFalse((albums.export_root / 'dataset-job2').exists())


if __name__ == '__main__':
    unittest.main()
