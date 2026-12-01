import json
from pathlib import Path
import tempfile
import unittest

from tools.infer_framing import APPLICABILITY, annotate, classify


class FramingTests(unittest.TestCase):
    def test_classifies_camera_language(self):
        cases = {
            '胸部以上中近景，头顶与下巴完整入镜。': 'chest',
            '肩部以上近景，头顶与下巴完整入镜。': 'chest',
            '腰部以上中景，头顶与下巴完整入镜。': 'waist',
            '镜头从完整头顶取到膝下。': 'waist',
            '画面从头顶到髋骨，头部约占画面高四分之一。': 'waist',
            '用全身取景容纳姿态，完整拍进头顶、双手和双鞋。': 'full',
            '全身远景，头和鞋完整。': 'full',
            '极近人像，头部约占画面高四分之三。': 'close',
            '头肩近景，鼻尖朝画面左侧的四分之三视图。': 'close',
            '拉远镜头，完整头顶与高腰长裤的裤腰同时入镜。': 'waist',
        }
        for prompt, framing in cases.items():
            self.assertEqual(classify(prompt), framing, prompt)

    def test_clothing_length_is_not_framing(self):
        self.assertIsNone(classify('整套为收腰西装式连衣裙，膝上长度、同色短西装外套。'))
        self.assertEqual(classify('用全身取景。整套为收腰西装式连衣裙，膝上长度。'), 'full')

    def test_contradictory_prompt_stays_unknown(self):
        self.assertIsNone(classify('胸部以上近景，同时腰部以上中景。'))
        self.assertIsNone(classify('A face close-up. The reference is full-body.'))

    def test_annotate_writes_applicability_and_reports_conflicts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'project.json'
        data = {'items': [
            dict(id='a', prompt='胸部以上中近景。', image='a.png'),
            dict(id='b', prompt='用全身取景。', image='b.png'),
            dict(id='c', prompt='无取景描述。', image='c.png'),
            dict(id='d', prompt='腰部以上中景。', image='d.png', applicability=dict(legs=True)),
        ]}
        path.write_text(json.dumps(data), encoding='utf-8')
        project = json.loads(path.read_text(encoding='utf-8'))
        project['_path'] = str(path)
        result = annotate(project, write=False)
        self.assertEqual(result['framing']['chest'], 1)
        self.assertEqual(result['framing']['unknown'], 1)
        self.assertEqual(result['conflicts'], ['d'])
        self.assertEqual(result['changed'], 2)
        self.assertFalse(result['written'])
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), data)

        project = json.loads(path.read_text(encoding='utf-8'))
        project['_path'] = str(path)
        result = annotate(project, write=True, force=True)
        self.assertTrue(result['written'])
        self.assertEqual(result['changed'], 3)
        written = {item['id']: item for item in json.loads(path.read_text(encoding='utf-8'))['items']}
        self.assertEqual(written['a']['framing'], 'chest')
        self.assertEqual(written['a']['applicability'], APPLICABILITY['chest'])
        self.assertEqual(written['b']['applicability'], APPLICABILITY['full'])
        self.assertEqual(written['d']['applicability'], APPLICABILITY['waist'])
        self.assertNotIn('framing', written['c'])
        self.assertNotIn('_path', json.loads(path.read_text(encoding='utf-8')))

    def test_annotate_is_idempotent(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'project.json'
        path.write_text(json.dumps({'items': [dict(id='a', prompt='用全身取景。', image='a.png')]}), encoding='utf-8')
        project = json.loads(path.read_text(encoding='utf-8'))
        project['_path'] = str(path)
        self.assertEqual(annotate(project, write=True)['changed'], 1)
        project = json.loads(path.read_text(encoding='utf-8'))
        project['_path'] = str(path)
        self.assertEqual(annotate(project, write=True)['changed'], 0)


if __name__ == '__main__':
    unittest.main()
