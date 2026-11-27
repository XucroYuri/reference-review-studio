import unittest

from tools.caption import clean, structured, wardrobe_from_prompt


class CaptionTests(unittest.TestCase):
    def test_structured_uses_checks_in_a_stable_order(self):
        item = dict(
            role='安然 anran', framing='chest',
            title='01 · 正面平视，鼻尖朝向镜头',
            checks={'pose': {'target': '正面平视，鼻尖朝向镜头'},
                    'expression': {'target': '闭唇轻笑'},
                    'wardrobe': {'target': '浅蓝色牛津布翻领衬衫'},
                    'scene': {'target': '浅灰背景，柔和窗光'}})
        self.assertEqual(structured(item),
                         '安然 anran。胸部以上。正面平视，鼻尖朝向镜头。闭唇轻笑。穿浅蓝色牛津布翻领衬衫。浅灰背景，柔和窗光')

    def test_structured_falls_back_to_title_and_prompt_wardrobe(self):
        item = dict(role='绯月樱 Cherry', framing='full', title='07 · A · 侧脸',
                    prompt='<image1> 提供角色身份。<image2> 核对同一人物的脸型。穿墨绿色工装外套配浅灰长裤。柔和窗光。')
        text = structured(item)
        self.assertIn('绯月樱 Cherry', text)
        self.assertIn('全身', text)
        self.assertIn('侧脸', text)
        self.assertIn('穿墨绿色工装外套配浅灰长裤', text)
        self.assertNotIn('<image1>', text)
        self.assertLessEqual(len(text), 400)

    def test_structured_strips_reference_boilerplate(self):
        item = dict(role='角色', prompt='同一位女性在不同拍摄场景下的身份参考。保持同一人物的脸型。')
        self.assertNotIn('身份参考', structured(item))
        self.assertNotIn('保持同一人物', structured(item))

    def test_repeated_title_and_wardrobe_collapse(self):
        item = dict(role='虚构角色', title='绿色上衣 · 微笑',
                    checks={'wardrobe': {'target': '绿色上衣'}})
        self.assertEqual(structured(item), '虚构角色。绿色上衣 · 微笑')

    def test_long_items_are_truncated(self):
        item = dict(role='角色', framing='full', checks={'scene': {'target': '景' * 500}})
        self.assertLessEqual(len(structured(item)), 400)

    def test_clean_and_wardrobe_helpers(self):
        self.assertEqual(clean('<image2> 核对同一人物的脸型。浅灰背景'), '浅灰背景')
        self.assertEqual(wardrobe_from_prompt('穿深蓝运动外套，浅灰背景。'), '深蓝运动外套')
        self.assertEqual(wardrobe_from_prompt('穿墨绿色工装外套配浅灰长裤。'), '墨绿色工装外套配浅灰长裤')


if __name__ == '__main__':
    unittest.main()
