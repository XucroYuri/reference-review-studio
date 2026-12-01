"""Generate a synthetic, non-personal demo with standard-library PNG output."""
import argparse
import json
from pathlib import Path
import struct
import zlib


def picture(path, offset, smile, shirt):
    width, height = 240, 300
    def color(x, y):
        a, b = x - 120 - offset, y - 102
        if y > 151 and ((x - 120) / 93)**2 + ((y - 258) / 107)**2 <= 1:
            return shirt
        if (a / 63)**2 + (b / 76)**2 <= 1 and (b < 0 or abs(a) > 45):
            return (34, 47, 51)
        if (a / 49)**2 + (b / 61)**2 <= 1:
            if (abs(a-19)<5 or abs(a+19)<5) and abs(b+5)<4:
                return (37, 48, 50)
            if abs(a) < 18 and abs(b-26+(a*a/70 if smile else 0)) < 2:
                return (147, 65, 66)
            return (232, 177, 142)
        return (214, 229, 225) if x//32 % 2 else (208, 225, 221)
    rows = b''.join(b'\0' + bytes(c for x in range(width) for c in color(x, y)) for y in range(height))
    def chunk(name, data):
        return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name+data))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width,height,8,2,0,0,0))
                     + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def make_demo(root):
    root.mkdir(parents=True)
    picture(root / 'reference.png', 0, False, (72,94,115))
    picture(root / 'result.png', 11, True, (38,116,108))
    picture(root / 'alternate.png', -8, False, (180,99,85))
    ref = dict(image='reference.png', label='合成基准')
    items = [dict(id='demo:01', batch='合成示例', role='虚构角色', title='绿色上衣 · 微笑', image='result.png',
                  references=[ref], prompt='画出同一角色的肩部以上肖像，穿绿色上衣，闭唇微笑。',
                  applicability=dict(waist_hips=False, legs=False), checks={'wardrobe':dict(target='绿色上衣',alternative='红色上衣')}),
             dict(id='demo:02', batch='合成示例', role='虚构角色', title='红色上衣 · 中性', image='alternate.png',
                  references=[ref], prompt='画出同一角色的肩部以上肖像，穿红色上衣，表情平静。',
                  applicability=dict(waist_hips=False, legs=False))]
    (root / 'project.json').write_text(json.dumps(dict(title='角色生成评审台 · 合成示例', items=items), ensure_ascii=False, indent=2), encoding='utf-8')
    (root / 'auto.json').write_text(json.dumps({'demo:01': {'wardrobe': {'score': 4, 'method': 'Synthetic demo fixture', 'provisional': True}}}),
                                   encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    make_demo(parser.parse_args().project)


if __name__ == '__main__':
    main()
