"""Infer framing and review applicability from a project manifest."""
import argparse
import json
from pathlib import Path

FRAMING = {
    # Camera language only. Clothing words such as 膝上长度 must not classify a shot.
    'full': ['用全身取景', '全身取景', '全身远景', '远景全身', '头顶到双鞋', '头顶、双手和双鞋',
             '完整拍进头顶', '从头到脚', '全身像', '头和鞋完整', 'full body', 'full-body', 'head to toe'],
    'close': ['面部特写', '脸部特写', '头部特写', '头肩特写', '头肩近景', '完整头顶至下颌',
              '完整头顶至下巴', '近距离脸部肖像', '极近人像', 'head and shoulders', 'head-and-shoulders', 'face close-up'],
    'chest': ['胸部以上', '胸上', '上胸', '中近景到胸部', '胸部中近景', '肩部以上', '肩线下方',
              '肩部和衣领可见', '胸像', '半身像', '半身', 'chest-up', 'chest up'],
    'waist': ['腰部以上', '髋骨', '裤腰', '膝下', '七分身', '大腿中段', '至大腿', '大腿以上', 'waist-up', 'waist up'],
}
# Dimensions that a crop cannot support. Face, expression, wardrobe, framing, scene,
# artifacts and prompt are always reviewable; they stay unset.
APPLICABILITY = {
    'close': {'upper_body': False, 'waist_hips': False, 'legs': False, 'pose': False},
    'chest': {'upper_body': True, 'waist_hips': False, 'legs': False, 'pose': False},
    'waist': {'upper_body': True, 'waist_hips': True, 'legs': False},
    'full': {'upper_body': True, 'waist_hips': True, 'legs': True},
}


def classify(prompt, title=''):
    """Return one framing category, or None when the prompt is silent or contradictory."""
    text = f'{prompt or ""}\n{title or ""}'.lower()
    hits = [name for name, words in FRAMING.items() if any(word in text for word in words)]
    return hits[0] if len(hits) == 1 else None


def annotate(project, write=False, force=False):
    counts, conflicts, changed = {}, [], 0
    for item in project['items']:
        framing = classify(item.get('prompt', ''), item.get('title', ''))
        counts[framing or 'unknown'] = counts.get(framing or 'unknown', 0) + 1
        if framing is None:
            continue
        applicability = APPLICABILITY[framing]
        if item.get('applicability') and any(item['applicability'].get(k) != v for k, v in applicability.items()):
            if not force:
                conflicts.append(item['id'])
                continue
        if item.get('framing') == framing and item.get('applicability') == applicability:
            continue
        item['framing'] = framing
        item['applicability'] = applicability
        changed += 1
    if write and changed:
        path = Path(project.pop('_path'))
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(path)
    else:
        project.pop('_path', None)
    return dict(framing=counts, changed=changed, conflicts=conflicts, written=write and changed > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--write', action='store_true', help='Rewrite project.json with inferred fields')
    parser.add_argument('--force', action='store_true', help='Override existing per-item applicability')
    args = parser.parse_args()
    project = json.loads(args.project.read_text(encoding='utf-8'))
    project['_path'] = str(args.project)
    result = annotate(project, args.write, args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('预览：加 --write 才会写回 project.json。')


if __name__ == '__main__':
    main()
