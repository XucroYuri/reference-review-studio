import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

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
