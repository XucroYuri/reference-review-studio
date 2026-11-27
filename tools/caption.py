"""Compose caption text from the structured metadata already in a review item."""
import argparse
import json
from pathlib import Path
import re

FRAMING = {'full': '全身', 'waist': '腰部以上', 'chest': '胸部以上', 'close': '头肩近景'}
CHECKS = [('pose', ''), ('expression', ''), ('wardrobe', '穿'), ('scene', '')]
TOKEN = re.compile(r'<image\s*\d+>|<[^>]{1,40}>')
BOILERPLATE = re.compile(r'[。，]?[^。，]*(身份参考|参考仅|不绘制骨架|画面不出现|仅提供|核对同一|身份来自|同一位女性在不同拍摄场景)[^。，]*[。，]?')
SEQUENCE = re.compile(r'^[\d一二三四五六七八九十]+[\s·]*')
GENERIC = re.compile(r'^(提供|保持|用于|参考|核对|身份来自|画面不|不绘制骨架|仅提供|同一位女性在不同拍摄场景)')


def clean(text):
    text = BOILERPLATE.sub('', TOKEN.sub('', str(text)))
    return ' '.join(text.replace('\n', ' ').split()).strip(' ，。;')


def title_text(title):
    title = SEQUENCE.sub('', (title or '').strip())
    title = re.sub(r'^[A-Z]\s*·\s*', '', title)
    return clean(title)


def wardrobe_from_prompt(prompt):
    found = re.search(r'穿[上着]?[：:]?(.*?)(?:。|；|，|画面|人物|$)', prompt or '')
    return clean(found.group(1)) if found else ''


def compact(parts):
    """Drop a part that only repeats a longer part (e.g. wardrobe vs a title that already names it)."""
    cores = [part[1:] if part.startswith('穿') else part for part in parts]
    return [part for index, part in enumerate(parts)
            if not any(other != index and cores[index] and cores[other] and cores[index] in cores[other]
                       for other in range(len(parts)))]


def structured(item, limit=400):
    """A deterministic caption: role, framing, pose, expression, wardrobe and scene."""
    parts = []
    role = clean(item.get('role') or '')
    if role and not GENERIC.match(role):
        parts.append(role)
    label = FRAMING.get(item.get('framing') or '')
    if label:
        parts.append(label)
    checks = item.get('checks') if isinstance(item.get('checks'), dict) else {}
    used_pose = False
    for key, prefix in CHECKS:
        body = checks.get(key)
        target = body.get('target') if isinstance(body, dict) else None
        target = clean(target) if target else ''
        if target and target not in parts:
            parts.append(prefix + target)
            used_pose = used_pose or key == 'pose'
    if not used_pose:
        title = title_text(item.get('title'))
        if title and title not in parts:
            parts.append(title)
    if 'wardrobe' not in checks:
        wardrobe = wardrobe_from_prompt(item.get('prompt'))
        if wardrobe and wardrobe not in parts:
            parts.append('穿' + wardrobe)
    text = '。'.join(compact(parts))
    return text[:limit].strip(' 。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path, help='Directory with project.json')
    parser.add_argument('--out', type=Path, help='Write item_id<TAB>caption lines')
    args = parser.parse_args()
    project = json.loads((args.project / 'project.json').read_text(encoding='utf-8'))
    lines = [f'{item["id"]}\t{structured(item)}' for item in project['items']]
    text = '\n'.join(lines) + '\n'
    if args.out:
        args.out.write_text(text, encoding='utf-8')
        print(f'{len(lines)} captions -> {args.out}')
    else:
        print(text, end='')


if __name__ == '__main__':
    main()
