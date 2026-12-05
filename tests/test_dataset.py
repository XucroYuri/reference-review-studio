import copy
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
from examples.make_demo import picture
from tools import build_dataset as builder
from tools.build_dataset import build, caption_for, dhash, dedupe, hamming, measure
from tools.verify_dataset import verify


def texture(path, seed):
    """Deterministic non-portrait image so synthetic face images cannot collide."""
    import random
    from PIL import Image
    rnd = random.Random(seed)
    image = Image.new('RGB', (64, 72))
    image.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(64 * 72)])
    image.save(path)


def write_changes(db, rows):
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(changes)')}
        if 'recheck' not in columns:
            conn.execute('ALTER TABLE changes ADD COLUMN recheck INTEGER NOT NULL DEFAULT 0')
        conn.executemany("""INSERT INTO changes(item,dimension,score,previous_score,state,previous_state,recheck)
                            VALUES(?,?,?,?,?,?,?)""",
                         [(row['item'], row['dimension'], row.get('score'), row.get('previous_score'),
                           row.get('state'), row.get('previous_state'), int(row.get('recheck', 0)))
                          for row in rows])


def write_ratings(db, rows):
    with sqlite3.connect(db) as conn:
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS ratings (
                item TEXT, dimension TEXT, score INTEGER, note TEXT NOT NULL, state TEXT NOT NULL,
                reviewer TEXT NOT NULL DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (item, dimension));
            CREATE TABLE IF NOT EXISTS changes (
                id INTEGER PRIMARY KEY, item TEXT, dimension TEXT, score INTEGER, note TEXT,
                state TEXT, previous_score INTEGER, previous_note TEXT, previous_state TEXT, automatic TEXT,
                updated TEXT DEFAULT CURRENT_TIMESTAMP);
        ''')
        conn.executemany('INSERT OR REPLACE INTO ratings(item,dimension,score,note,state) VALUES(?,?,?,?,?)', rows)


class DatasetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        picture(self.project / 'a.png', 0, False, (72, 94, 115))
        picture(self.project / 'b.png', 11, True, (38, 116, 108))
        picture(self.project / 'c.png', -8, False, (180, 99, 85))
        picture(self.project / 'd.png', 5, True, (12, 40, 90))
        shutil.copyfile(self.project / 'a.png', self.project / 'dup.png')
        if app.Image is not None:
            from PIL import Image, PngImagePlugin
            with Image.open(self.project / 'a.png') as image:
                image.load()
                meta = PngImagePlugin.PngInfo()
                meta.add_text('comment', 're-encoded')
                image.save(self.project / 'near.png', pnginfo=meta)
        items = [dict(id='gen_a', image='a.png', title='绿色上衣 · 微笑', role='anran', batch='demo',
                      seed=42, image_sha256=builder.digest(self.project / 'a.png'),
                      workflow_sha256='d' * 64, models=['x.safetensors']),
                 dict(id='gen_b', image='b.png', title='红色上衣', role='anran', batch='demo'),
                 dict(id='gen_c', image='c.png', title='中性表情', role='anran', batch='demo'),
                 dict(id='gen_d', image='d.png', title='待判断', role='anran', batch='demo'),
                 dict(id='gen_e', image='missing.png', title='缺文件', role='anran', batch='demo'),
                 dict(id='gen_f', image='missing2.png', title='未判断', role='anran', batch='demo'),
                 dict(id='gen_dup', image='dup.png', title='重复', role='anran', batch='demo'),
                 dict(id='gen_near', image='near.png', title='近似重复', role='anran', batch='demo')]
        (self.project / 'project.json').write_text(json.dumps({'items': items}), encoding='utf-8')
        (self.project / 'auto.json').write_text('{}', encoding='utf-8')
        write_ratings(self.project / 'reviews.sqlite3', [
            ('gen_a', 'likeness', 1, '', 'rated'), ('gen_a', 'artifacts', 5, '', 'rated'),
            ('gen_b', 'likeness', 1, '', 'rated'), ('gen_b', 'artifacts', 2, '', 'rated'),
            ('gen_c', 'likeness', 0, '', 'rated'), ('gen_c', 'artifacts', 5, '', 'rated'),
            ('gen_d', 'likeness', None, '', 'pending'), ('gen_d', 'artifacts', 5, '', 'rated'),
            ('gen_e', 'likeness', 1, '', 'rated'), ('gen_e', 'artifacts', 5, '', 'rated'),
            ('gen_dup', 'likeness', 1, '', 'rated'), ('gen_dup', 'artifacts', 5, '', 'rated'),
            ('gen_near', 'likeness', 1, '', 'rated'), ('gen_near', 'artifacts', 5, '', 'rated')])
        self.export = self.root / 'export'
        (self.export / 'crop').mkdir(parents=True)
        (self.export / 'original').mkdir()
        texture(self.export / 'crop' / '00001.png', 1)
        texture(self.export / 'crop' / '00002.png', 2)
        texture(self.export / 'original' / '00001.png', 3)
        records = [dict(schema=2, source='p1.jpg', album='安然anran/v1/01', note='正面', source_sha256='a' * 64,
                        output_crop='crop/00001.png', output_original='original/00001.png'),
                   dict(schema=2, source='p2.jpg', album='yome/02', note='', source_sha256='b' * 64,
                        output_crop='crop/00002.png', output_original=None)]
        (self.export / 'manifest.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in records), encoding='utf-8')
        self.spec = dict(
            out=str(self.root / 'dataset'), project=str(self.project),
            generated=dict(require_likeness=True, min_scores={'artifacts': 3}, caption='title'),
            real=dict(manifests=[str(self.export / 'manifest.jsonl')], include_crop=True,
                      include_original=True, role='from_album', caption_template='{album} · {kind}'),
            split=dict(val_fraction=0.0, seed='test'),
            dedupe=dict(enabled=True, near_duplicate_hamming=6))

    def test_force_preserves_rejected_images_and_references_inside_output(self):
        output = self.root / 'existing-output'
        output.mkdir()
        image = output / 'rejected.png'
        reference = output / 'reference.png'
        picture(image, 0, False, (10, 20, 30))
        picture(reference, 1, False, (50, 60, 70))
        data = json.loads((self.project / 'project.json').read_text())
        data['items'].append(dict(id='rejected', image=str(image), references=[dict(image=str(reference))]))
        (self.project / 'project.json').write_text(json.dumps(data))
        spec = copy.deepcopy(self.spec)
        spec['out'] = str(output)
        for include in (True, False):
            spec['generated']['include'] = include
            with self.assertRaisesRegex(ValueError, '输出目录包含数据集输入'):
                build(spec, force=True)
            self.assertTrue(image.is_file())
            self.assertTrue(reference.is_file())

    def test_build_filters_dedupes_and_writes_manifest(self):
        result = build(copy.deepcopy(self.spec))
        self.assertEqual(result['counts'], {'train': 4, 'val': 0})
        self.assertEqual(result['skipped']['likeness_no'], 1)
        self.assertEqual(result['skipped']['likeness_pending'], 2)
        self.assertEqual(result['skipped']['low_score:artifacts'], 1)
        self.assertEqual(result['skipped']['missing_file'], 1)
        self.assertEqual(result['skipped']['exact_duplicate'], 1)
        self.assertEqual(result['skipped']['near_duplicate'], 1)
        out = Path(result['out'])
        rows = [json.loads(line) for line in (out / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(len(rows), 4)
        by_id = {row['id']: row for row in rows}
        generated = by_id['gen:gen_a']
        self.assertEqual(generated['caption'], '绿色上衣 · 微笑')
        self.assertEqual(generated['gate']['scores'], {'artifacts': 5})
        self.assertIn('reviewer', generated['gate'])
        self.assertEqual(generated['provenance']['batch'], 'demo')
        self.assertEqual(generated['provenance']['seed'], 42)
        self.assertEqual(generated['provenance']['image_sha256'], generated['sha256'])
        self.assertEqual(generated['provenance']['workflow_sha256'], 'd' * 64)
        self.assertEqual(generated['provenance']['models'], ['x.safetensors'])
        for row in rows:
            path = out / row['path']
            self.assertTrue(path.is_file(), row['path'])
            self.assertEqual(len(row['sha256']), 64)
            self.assertTrue((out / 'images' / (Path(row['path']).stem + '.txt')).is_file())
        real = by_id['real:安然anran-v1-01:p1.jpg:crop']
        self.assertEqual(real['role'], '安然anran')
        self.assertEqual(real['caption'], '安然anran/v1/01 · crop')
        self.assertEqual(real['gate']['source_sha256'], 'a' * 64)
        self.assertIn('安然anran/v1/01', real['group'])
        summary = json.loads((out / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(summary['by_source'], {'generated': 1, 'real': 3})
        self.assertEqual(summary['counts'], {'train': 4, 'val': 0})
        self.assertIn('project.json', summary['inputs'])
        self.assertIn('reviews.sqlite3', summary['inputs'])
        self.assertEqual(len((out / 'skipped.jsonl').read_text(encoding='utf-8').splitlines()), 7)

    def test_changed_generated_bytes_are_excluded_until_reviewed_bytes_return(self):
        image = self.project / 'a.png'
        original = image.read_bytes()
        expected = builder.digest(image)
        review_db = self.project / 'reviews.sqlite3'
        history = review_db.read_bytes()
        for seed, dedupe_enabled, require_likeness in ((7, True, True), (19, False, True), (41, False, False)):
            with self.subTest(seed=seed, dedupe=dedupe_enabled, require_likeness=require_likeness):
                texture(image, seed)
                replacement = builder.digest(image)
                self.assertNotEqual(replacement, expected)
                spec = copy.deepcopy(self.spec)
                spec['out'] = str(self.root / f'dataset-{seed}')
                spec['dedupe']['enabled'] = dedupe_enabled
                spec['generated']['require_likeness'] = require_likeness
                preview = build(spec, dry_run=True)
                self.assertEqual(preview['skipped']['image_sha256_mismatch'], 1)
                self.assertFalse(Path(spec['out']).exists())
                result = build(spec)
                self.assertEqual(result['counts'], preview['counts'])
                self.assertEqual(result['skipped'], preview['skipped'])
                out = Path(result['out'])
                rows = [json.loads(line) for line in (out / 'manifest.jsonl').read_text().splitlines()]
                self.assertTrue(rows)
                self.assertNotIn('gen:gen_a', {row['id'] for row in rows})
                self.assertNotIn(replacement, {row['sha256'] for row in rows})
                skipped = [json.loads(line) for line in (out / 'skipped.jsonl').read_text().splitlines()]
                self.assertIn(dict(kind='generated', id='gen:gen_a', reason='image_sha256_mismatch',
                                   expected_sha256=expected, actual_sha256=replacement), skipped)
                self.assertEqual(builder.digest(image), replacement)

        image.write_bytes(original)
        out = Path(build(self.spec)['out'])
        rows = [json.loads(line) for line in (out / 'manifest.jsonl').read_text().splitlines()]
        self.assertEqual(next(row['sha256'] for row in rows if row['id'] == 'gen:gen_a'), expected)
        self.assertEqual(review_db.read_bytes(), history)

    def test_legacy_missing_and_invalid_generated_hashes_are_reported_separately(self):
        actual = builder.digest(self.project / 'a.png')
        cases = {
            'legacy_absent': {},
            'legacy_null': {'image_sha256': None},
            'legacy_empty': {'image_sha256': ''},
            'verified': {'image_sha256': actual.upper()},
            'invalid_short': {'image_sha256': 'a' * 63},
            'invalid_nonhex': {'image_sha256': 'z' * 64},
            'invalid_type': {'image_sha256': []},
            'missing_with_hash': {'image': 'missing.png', 'image_sha256': actual},
            'missing_without_hash': {'image': 'missing.png'},
        }
        items = [{'id': item_id, 'image': 'a.png', **fields} for item_id, fields in cases.items()]
        (self.project / 'project.json').write_text(json.dumps({'items': items}), encoding='utf-8')
        write_ratings(self.project / 'reviews.sqlite3', [(item_id, 'likeness', 1, '', 'rated') for item_id in cases])
        spec = dict(self.spec, generated={}, real={}, dedupe={'enabled': False})
        preview = build(spec, dry_run=True)
        self.assertEqual(preview['skipped'], {'invalid_image_sha256': 3, 'missing_file': 2})
        self.assertEqual(preview['samples'], 4)
        self.assertTrue(any('3 个' in warning and 'image_sha256' in warning for warning in preview['warnings']))
        result = build(spec)
        out = Path(result['out'])
        summary = json.loads((out / 'summary.json').read_text())
        self.assertEqual(summary['warnings'], preview['warnings'])
        self.assertEqual(result['warnings'], preview['warnings'])
        rows = [json.loads(line) for line in (out / 'manifest.jsonl').read_text().splitlines()]
        self.assertEqual({row['id'] for row in rows}, {'gen:legacy_absent', 'gen:legacy_null', 'gen:legacy_empty', 'gen:verified'})
        for row in rows:
            with self.subTest(item=row['id']):
                self.assertEqual(row['sha256'], actual)
                expected = actual.upper() if row['id'] == 'gen:verified' else None
                self.assertEqual(row['provenance'].get('image_sha256'), expected)

    def test_generated_image_changed_after_measurement_cannot_publish(self):
        out = Path(build(self.spec)['out'])
        published = (out / 'manifest.jsonl').read_bytes()
        image = self.project / 'a.png'
        copy2 = shutil.copy2

        def change_before_copy(source, target):
            if Path(source) == image:
                texture(image, 5)
            return copy2(source, target)

        with mock.patch.object(builder.shutil, 'copy2', side_effect=change_before_copy):
            with self.assertRaisesRegex(ValueError, 'sha256 不匹配'):
                build(self.spec, force=True)
        self.assertEqual((out / 'manifest.jsonl').read_bytes(), published)

    def test_split_keeps_groups_whole(self):
        spec = copy.deepcopy(self.spec)
        spec['split'] = dict(val_fraction=0.5, seed='test')
        result = build(spec)
        self.assertTrue(result['val_groups'])
        rows = [json.loads(line) for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual({row['split'] for row in rows}, {'train', 'val'})
        groups = {}
        for row in rows:
            groups.setdefault(row['group'], set()).add(row['split'])
        self.assertTrue(all(len(splits) == 1 for splits in groups.values()), groups)
        self.assertEqual(sum(1 for row in rows if row['split'] == 'val'), sum(
            len([r for r in rows if r['group'] == group]) for group in result['val_groups']))

    def test_aesthetic_dislike_is_excluded_by_default(self):
        with sqlite3.connect(self.project / 'reviews.sqlite3') as conn:
            conn.execute("INSERT OR REPLACE INTO ratings(item,dimension,score,note,state) "
                         "VALUES('gen_a','aesthetic',0,'显老','rated')")
        result = build(self.spec)
        self.assertEqual(result['skipped'].get('aesthetic_dislike'), 1)
        ids = {json.loads(line)['id'] for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()}
        self.assertNotIn('gen:gen_a', ids)
        spec = copy.deepcopy(self.spec)
        spec['generated']['exclude_aesthetic_dislike'] = False
        spec['out'] = str(self.root / 'dataset-include')
        result = build(spec)
        ids = {json.loads(line)['id'] for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()}
        self.assertIn('gen:gen_a', ids)

    def test_require_human_dimension_rejects_system_defaults(self):
        with sqlite3.connect(self.project / 'reviews.sqlite3') as conn:
            conn.execute("UPDATE ratings SET reviewer='系统' WHERE item='gen_a' AND dimension='artifacts'")
        spec = copy.deepcopy(self.spec)
        spec['generated']['require_human'] = ['artifacts']
        result = build(spec)
        self.assertEqual(result['skipped'].get('system_default:artifacts'), 1)
        ids = {json.loads(line)['id'] for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()}
        self.assertNotIn('gen:gen_a', ids)

    def test_inapplicable_human_score_is_rejected(self):
        with sqlite3.connect(self.project / 'reviews.sqlite3') as conn:
            conn.execute("INSERT OR REPLACE INTO ratings(item,dimension,score,note,state) "
                         "VALUES('gen_a','legs',5,'','rated')")
        project = json.loads((self.project / 'project.json').read_text(encoding='utf-8'))
        for item in project['items']:
            if item['id'] == 'gen_a':
                item['applicability'] = dict(legs=False)
        (self.project / 'project.json').write_text(json.dumps(project), encoding='utf-8')
        result = build(self.spec)
        self.assertEqual(result['skipped'].get('inapplicable_score:legs'), 1)
        ids = {json.loads(line)['id'] for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()}
        self.assertNotIn('gen:gen_a', ids)

    def test_unstable_recheck_blocks_item_when_required(self):
        write_changes(self.project / 'reviews.sqlite3', [
            dict(item='gen_a', dimension='likeness', score=1, previous_score=None, state='rated', previous_state=None, recheck=0),
            dict(item='gen_a', dimension='likeness', score=0, previous_score=1, state='rated', previous_state='rated', recheck=1)])
        spec = copy.deepcopy(self.spec)
        spec['generated']['require_stable'] = True
        result = build(spec)
        self.assertEqual(result['skipped'].get('unstable_likeness'), 1)
        ids = {json.loads(line)['id'] for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()}
        self.assertNotIn('gen:gen_a', ids)
        spec['generated']['require_stable'] = False
        result = build(copy.deepcopy(spec), force=True)
        ids = {json.loads(line)['id'] for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()}
        self.assertIn('gen:gen_a', ids)

    def test_structured_caption_mode_uses_item_metadata(self):
        spec = copy.deepcopy(self.spec)
        spec['generated']['caption'] = 'structured'
        spec.pop('real')
        result = build(spec)
        rows = [json.loads(line) for line in (Path(result['out']) / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
        caption = rows[0]['caption']
        self.assertIn('anran', caption)
        self.assertIn('绿色上衣', caption)

    def test_single_group_cannot_produce_validation(self):
        spec = copy.deepcopy(self.spec)
        spec.pop('real')
        spec['split'] = dict(val_fraction=0.5, seed='test')
        result = build(spec)
        self.assertEqual(result['counts'], {'train': 1, 'val': 0})
        self.assertEqual(result['val_groups'], [])
        summary = json.loads((Path(result['out']) / 'summary.json').read_text(encoding='utf-8'))
        self.assertIn('单个分组', summary['split']['note'])

    def test_duplicate_and_existing_output_guards(self):
        build(copy.deepcopy(self.spec))
        with self.assertRaises(ValueError):
            build(copy.deepcopy(self.spec))
        result = build(copy.deepcopy(self.spec), force=True)
        self.assertEqual(result['counts'], {'train': 4, 'val': 0})

    def test_empty_selection_is_an_error(self):
        spec = copy.deepcopy(self.spec)
        spec.pop('real')
        spec['generated']['min_scores'] = {'artifacts': 99}
        with self.assertRaises(ValueError):
            build(spec)

    def test_force_preflights_manifest_selected_assets_and_output_hashes(self):
        out = Path(build(self.spec)['out'])
        prior = (out / 'manifest.jsonl').read_bytes()
        manifest = self.export / 'manifest.jsonl'
        records = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines()]
        original = self.export / records[0]['output_original']
        with mock.patch.object(builder, 'write_dataset') as writer:
            missing = copy.deepcopy(self.spec)
            missing['real']['manifests'].append(str(self.export / 'missing.jsonl'))
            with self.assertRaisesRegex(ValueError, 'missing.jsonl'):
                build(missing, force=True)
            original.unlink()
            with self.assertRaisesRegex(ValueError, records[0]['output_original']):
                build(self.spec, force=True)
            records[0]['output_crop_sha256'] = '0' * 64
            manifest.write_text(''.join(json.dumps(row) + '\n' for row in records), encoding='utf-8')
            crops = copy.deepcopy(self.spec)
            crops['real']['include_original'] = False
            with self.assertRaisesRegex(ValueError, 'sha256.*不匹配'):
                build(crops, force=True)
            writer.assert_not_called()
        records[0]['output_crop_sha256'] = builder.digest(self.export / records[0]['output_crop']).upper()
        manifest.write_text(''.join(json.dumps(row) + '\n' for row in records), encoding='utf-8')
        self.assertEqual(build(crops, dry_run=True)['by_source']['real'], 2)
        self.assertEqual((out / 'manifest.jsonl').read_bytes(), prior)

    def test_failed_stage_verification_or_rename_preserves_old_output(self):
        out = Path(build(self.spec)['out'])
        marker = out / 'old-output'
        marker.write_text('kept', encoding='utf-8')

        def verify_damaged_stage(stage, *, strict):
            self.assertTrue(marker.is_file())
            (stage / 'skipped.jsonl').unlink()
            return verify(stage, strict=strict)

        with mock.patch.object(builder, 'verify', side_effect=verify_damaged_stage):
            with self.assertRaisesRegex(ValueError, 'skipped.jsonl'):
                build(self.spec, force=True)
        self.assertTrue(marker.is_file())

        rename = Path.rename

        def fail_publish(path, target):
            if target == out and '.partial-' in path.parent.name:
                raise OSError('simulated failure to publish')
            return rename(path, target)

        with mock.patch.object(Path, 'rename', fail_publish):
            with self.assertRaisesRegex(OSError, 'simulated failure to publish'):
                build(self.spec, force=True)
        self.assertEqual(marker.read_text(encoding='utf-8'), 'kept')
        self.assertEqual(list(out.parent.glob(f'.{out.name}.*')), [])

    def test_dry_run_matches_build_when_dedupe_is_disabled(self):
        spec = copy.deepcopy(self.spec)
        spec['out'] = str(self.root / 'absent' / 'dataset')
        spec['dedupe']['enabled'] = False
        preview = build(spec, dry_run=True)
        self.assertTrue(preview['dry_run'])
        self.assertFalse(Path(spec['out']).parent.exists())
        self.assertEqual(preview['by_source'], {'generated': 3, 'real': 3})
        self.assertNotIn('exact_duplicate', preview['skipped'])
        result = build(spec)
        self.assertEqual(result['counts'], preview['counts'])
        self.assertEqual(result['skipped'], preview['skipped'])
        self.assertEqual(verify(result['out'], strict=True)['errors'], [])

    def test_unreadable_files_are_reported(self):
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        (self.export / 'crop' / '00003.png').write_text('not an image')
        records = json.loads((self.export / 'manifest.jsonl').read_text(encoding='utf-8').splitlines()[0])
        records['output_crop'] = 'crop/00003.png'
        with (self.export / 'manifest.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(records) + '\n')
        result = build(copy.deepcopy(self.spec))
        self.assertEqual(result['skipped'].get('unreadable'), 1)

    def test_helpers(self):
        self.assertEqual(caption_for({'title': 'T', 'prompt': 'P'}, 'title'), 'T')
        self.assertEqual(caption_for({'title': 'T', 'prompt': 'P'}, 'prompt'), 'P')
        self.assertEqual(caption_for({'title': 'T'}, 'none'), '')
        if app.Image is None:
            self.skipTest('Pillow is not installed')
        first = dhash(self.project / 'a.png')
        second = dhash(self.project / 'near.png')
        other = dhash(self.project / 'c.png')
        self.assertEqual(first, second)
        self.assertEqual(hamming(first, second), 0)
        self.assertGreater(hamming(first, other), 6)


if __name__ == '__main__':
    unittest.main()
