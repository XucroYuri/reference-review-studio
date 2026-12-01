import json
from pathlib import Path
import tempfile
import unittest

import app
from examples.make_demo import picture
from tools.import_comfy import describe


@unittest.skipIf(app.Image is None, 'Pillow is required for PNG metadata')
class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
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

    def test_describe_records_hashes_models_and_seed(self):
        record, name = describe(self.outputs / 'pilot_01.png', self.outputs, self.inputs)
        self.assertEqual(name, 'pilot_01.png')
        self.assertEqual(record['seed'], 777)
        self.assertEqual(record['prompt'], 'same character, chest-up')
        self.assertEqual(record['framing'], 'chest')
        self.assertIs(record['applicability']['legs'], False)
        self.assertEqual(record['image_sha256'], __import__('hashlib').sha256(
            (self.outputs / 'pilot_01.png').read_bytes()).hexdigest())
        self.assertEqual(record['workflow_sha256'], __import__('hashlib').sha256(
            json.dumps(self.graph).encode()).hexdigest())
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


if __name__ == '__main__':
    unittest.main()
