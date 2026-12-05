from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import app
from examples.make_demo import picture
from tools.import_comfy import describe


@unittest.skipIf(app.Image is None, 'Pillow is required for PNG metadata')
class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / 'review'
        self.manifest = self.project / 'project.json'
        self.outputs = (self.root / 'outputs').resolve()
        self.outputs.mkdir()
        graph = {
            '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'base.safetensors'}},
            '2': {'class_type': 'LoraLoader', 'inputs': {'lora_name': 'look.safetensors', 'model': ['1', 0]}},
            '3': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
            '4': {'class_type': 'TextEncodeQwenImage21', 'inputs': {'prompt': 'same character, chest-up', 'image': ['3', 0]}},
            '5': {'class_type': 'KSampler', 'inputs': {'seed': 777, 'model': ['2', 0], 'positive': ['4', 0]}},
            '6': {'class_type': 'SaveImage', 'inputs': {'filename_prefix': 'pilot', 'images': ['5', 0]}},
        }
        self.graph = graph
        from PIL import Image, PngImagePlugin
        image = Image.new('RGB', (80, 100), (30, 40, 50))
        info = PngImagePlugin.PngInfo()
        info.add_text('prompt', json.dumps(graph))
        image.save(self.outputs / 'pilot_01.png', pnginfo=info)
        ref = self.root / 'inputs'
        ref.mkdir()
        picture(ref / 'ref.png', 0, False, (72, 94, 115))
        self.inputs = ref.resolve()

    def run_import(self, outputs=None):
        importer = Path(__file__).resolve().parents[1] / 'tools' / 'import_comfy.py'
        return subprocess.run([
            sys.executable, str(importer), '--outputs', str(outputs or self.outputs),
            '--inputs', str(self.inputs), '--project', str(self.project), '--batch', 'pilot', '--role', '角色',
        ], check=True, capture_output=True, text=True)

    def test_describe_records_hashes_models_and_seed(self):
        record, name = describe(self.outputs / 'pilot_01.png', self.outputs, self.inputs)
        self.assertEqual(name, 'pilot_01.png')
        self.assertEqual(record['seed'], 777)
        self.assertEqual(record['prompt'], 'same character, chest-up')
        self.assertEqual(record['framing'], 'chest')
        self.assertIs(record['applicability']['legs'], False)
        self.assertEqual(record['image_sha256'], sha256((self.outputs / 'pilot_01.png').read_bytes()).hexdigest())
        self.assertEqual(record['workflow_sha256'], sha256(json.dumps(self.graph).encode()).hexdigest())
        self.assertEqual(record['models'], ['base.safetensors', 'look.safetensors'])
        self.assertEqual(record['references'][0]['image'], str((self.inputs / 'ref.png').resolve()))

    def test_describe_handles_missing_metadata(self):
        from PIL import Image
        Image.new('RGB', (40, 40), (1, 2, 3)).save(self.outputs / 'plain.png')
        record, _ = describe(self.outputs / 'plain.png', self.outputs, None)
        self.assertEqual(record['prompt'], '')
        self.assertNotIn('workflow_sha256', record)
        self.assertNotIn('models', record)
        self.assertNotIn('framing', record)
        self.assertIn('image_sha256', record)

    def test_description_and_hash_use_the_same_version_during_replacement(self):
        from PIL import Image
        path = self.outputs / 'pilot_01.png'
        alternate = self.root / 'plain.png'
        Image.new('RGB', (10, 20), 'blue').save(alternate)
        with_prompt, plain = path.read_bytes(), alternate.read_bytes()
        read_bytes = Path.read_bytes
        for first, second, expected_seed in ((with_prompt, plain, 777), (plain, with_prompt, None)):
            with self.subTest(seed=expected_seed):
                path.write_bytes(first)

                def replace_after_read(source):
                    data = read_bytes(source)
                    if source == path:
                        source.write_bytes(second)
                    return data

                with mock.patch.object(Path, 'read_bytes', replace_after_read):
                    record, _ = describe(path, self.outputs, self.inputs)
                self.assertEqual(record['image_sha256'], sha256(first).hexdigest())
                self.assertEqual(record.get('seed'), expected_seed)
                self.assertEqual(path.read_bytes(), second)

    def test_same_bytes_reimport_preserves_separate_paths_and_review_history(self):
        names = ('pilot_01.png', 'scenes/pilot_01.png', '分支/pilot_01.png')
        png = (self.outputs / names[0]).read_bytes()
        relocated = self.root / 'other-outputs'
        for root in (self.outputs, relocated):
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png)
        self.project.mkdir()
        saved_file = self.project / 'project.tmp'
        saved_file.write_bytes(b'user draft')
        self.assertIn('Imported 3 new items, skipped 0', self.run_import().stdout)
        self.assertEqual(saved_file.read_bytes(), b'user draft')
        manifest = json.loads(self.manifest.read_text(encoding='utf-8'))
        items = {item['image']: item for item in manifest['items']}
        for name in names:
            with self.subTest(name=name):
                item = items[str(self.outputs / name)]
                self.assertEqual(item['id'], sha256(f'pilot\n角色\n{name}'.encode()).hexdigest()[:24])
                self.assertEqual(item['image_sha256'], sha256(png).hexdigest())
        rated = items[str(self.outputs / names[0])]
        rated['image_sha256'] = rated['image_sha256'].upper()
        rated['title'] = '保留手写标题'
        self.manifest.write_text(json.dumps(manifest), encoding='utf-8')
        desk = app.Studio(self.project)
        desk.feedback(dict(item=rated['id'], dimension='likeness', score=1, note='原判断'))
        history = desk.db.read_bytes()

        for root in (self.outputs, relocated):
            with self.subTest(root=root.name):
                result = self.run_import(root)
                self.assertIn('Imported 0 new items, skipped 0', result.stdout)
                self.assertEqual(result.stderr, '')
                self.assertEqual(json.loads(self.manifest.read_text(encoding='utf-8'))['items'], manifest['items'])
                self.assertEqual(desk.db.read_bytes(), history)

        (self.project / 'other.png').write_bytes((self.inputs / 'ref.png').read_bytes())
        for stored, reason in (('missing.png', 'image is missing'), ('other.png', 'differs from its recorded image_sha256')):
            with self.subTest(stored=stored):
                rated['image'] = stored
                self.manifest.write_text(json.dumps(manifest), encoding='utf-8')
                result = self.run_import(relocated)
                self.assertIn('Imported 0 new items, skipped 1', result.stdout)
                self.assertIn(reason, result.stderr)
                self.assertIn(str(relocated / names[0]), result.stderr)
                self.assertEqual(json.loads(self.manifest.read_text(encoding='utf-8'))['items'], manifest['items'])
                self.assertEqual(desk.db.read_bytes(), history)

    def test_changed_content_skips_conflicts_and_imports_other_items(self):
        from PIL import Image
        changes = {'pilot_01.png': (10, 20, 30), 'scene/pilot_02.png': (55, 65, 75), '第三张.png': (100, 0, 9)}
        original = (self.outputs / 'pilot_01.png').read_bytes()
        for name in changes:
            path = self.outputs / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
        self.run_import()
        previous = json.loads(self.manifest.read_text(encoding='utf-8'))['items']
        desk = app.Studio(self.project)
        for item in previous:
            desk.feedback(dict(item=item['id'], dimension='likeness', score=1))
        history = desk.db.read_bytes()

        for name, color in changes.items():
            Image.new('RGB', (25, 30), color).save(self.outputs / name)
        replacement = {name: (self.outputs / name).read_bytes() for name in changes}
        Image.new('RGB', (36, 24), (111, 22, 11)).save(self.outputs / 'new.png')
        result = self.run_import()
        self.assertIn('Imported 1 new items, skipped 3', result.stdout)
        items = json.loads(self.manifest.read_text(encoding='utf-8'))['items']
        self.assertEqual(items[:-1], previous)
        self.assertEqual(items[-1]['image'], str(self.outputs / 'new.png'))
        for item in previous:
            name = Path(item['image']).relative_to(self.outputs).as_posix()
            with self.subTest(name=name):
                self.assertIn(f'Skip {name} (item {item["id"]})', result.stderr)
                self.assertNotEqual(item['image_sha256'], sha256(replacement[name]).hexdigest())
                self.assertEqual((self.outputs / name).read_bytes(), replacement[name])
        self.assertEqual(result.stderr.count('does not match the recorded image_sha256'), len(changes))
        self.assertEqual(desk.db.read_bytes(), history)

    def test_legacy_reimports_keep_unverified_items_unmodified(self):
        image = (self.outputs / 'pilot_01.png').read_bytes()
        for name in ('legacy-a.png', 'legacy-b.png'):
            (self.outputs / name).write_bytes(image)
        self.run_import()
        manifest = json.loads(self.manifest.read_text(encoding='utf-8'))
        missing, blank, null = manifest['items']
        missing.pop('image_sha256')
        blank['image_sha256'] = ''
        null['image_sha256'] = None
        self.manifest.write_text(json.dumps(manifest), encoding='utf-8')

        result = self.run_import()
        self.assertIn('Imported 0 new items, skipped 3', result.stdout)
        self.assertEqual(result.stderr.count('No recorded image_sha256'), 3)
        self.assertEqual(json.loads(self.manifest.read_text(encoding='utf-8')), manifest)


if __name__ == '__main__':
    unittest.main()
