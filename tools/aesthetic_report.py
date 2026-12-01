"""Summarize the desk's aesthetic-preference labels.

The aesthetic flag is deliberately separate from the likeness decision:
`像但不喜欢` keeps the identity inclusion (`likeness = 1`) and adds an
`aesthetic` row with score 0 plus an optional reason. This report shows how
often that happens, by batch/role/reason, without changing any label.

    python tools/aesthetic_report.py .local/review --json .local/aesthetic.json
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sqlite3


def read_project(project):
    root = Path(project).resolve()
    data = json.loads((root / 'project.json').read_text(encoding='utf-8'))
    ratings = defaultdict(dict)
    db = root / 'reviews.sqlite3'
    if db.is_file():
        with sqlite3.connect(db) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'ratings' in tables:
                columns = {row[1] for row in conn.execute('PRAGMA table_info(ratings)')}
                reviewer = ',reviewer' if 'reviewer' in columns else ''
                query = 'SELECT item,dimension,score,note,state' + reviewer + ' FROM ratings'
                for row in conn.execute(query):
                    ratings[row[0]][row[1]] = dict(
                        score=row[2], note=row[3], state=row[4],
                        reviewer=row[5] if reviewer else '')
    return root, data, ratings


def report(project):
    root, data, ratings = read_project(project)
    items = data.get('items', [])
    by_id = {item['id']: item for item in items}
    judged = yes = 0
    for item in items:
        likeness = ratings.get(item['id'], {}).get('likeness')
        if likeness and likeness.get('state') != 'pending':
            judged += 1
            if likeness.get('score') == 1:
                yes += 1
    dislikes = []
    reasons = Counter()
    batches = Counter()
    roles = Counter()
    preference_levels = Counter()
    acceptable = 0
    for item in items:
        pref = ratings.get(item['id'], {}).get('preference')
        if pref and type(pref.get('score')) is int and 1 <= pref['score'] <= 5:
            preference_levels[pref['score']] += 1
        row = ratings.get(item['id'], {}).get('aesthetic')
        if not row or row.get('state') != 'rated':
            continue
        if row.get('score') == 1:
            acceptable += 1
            continue
        reason = row.get('note') or '未分类'
        dislikes.append(dict(id=item['id'], batch=item.get('batch', ''), role=item.get('role', ''),
                             image=item.get('image', ''), reason=reason,
                             reviewer=row.get('reviewer') or '', updated=row.get('updated', '')))
        reasons[reason] += 1
        batches[item.get('batch', '')] += 1
        roles[item.get('role', '')] += 1
    return dict(project=data.get('title', ''), path=str(root), items=len(items),
                judged=judged, likeness_yes=yes,
                labels=len(dislikes) + acceptable, disliked=len(dislikes), acceptable=acceptable,
                dislike_rate=round(len(dislikes) / yes, 4) if yes else None,
                reasons=dict(sorted(reasons.items())), batches=dict(sorted(batches.items())),
                roles=dict(sorted(roles.items())),
                preference_levels=dict(sorted(preference_levels.items())), disliked_items=dislikes)


def text(result):
    lines = [f"项目 {result['project']}：{result['items']} 项，已判断 {result['judged']}，像 {result['likeness_yes']}"]
    rate = '—' if result['dislike_rate'] is None else f"{result['dislike_rate']:.0%}"
    lines.append(f"审美不喜欢：{result['disliked']} 条（占已批准 {rate}），另有可接受 {result['acceptable']} 条")
    if result['reasons']:
        lines.append('原因：' + '，'.join(f'{reason} {count}' for reason, count in result['reasons'].items()))
    if result['batches']:
        lines.append('批次：' + '，'.join(f'{batch} {count}' for batch, count in result['batches'].items()))
    if result['roles']:
        lines.append('角色：' + '，'.join(f'{role} {count}' for role, count in result['roles'].items()))
    if result['preference_levels']:
        lines.append('五级偏好：' + '，'.join(f'{level}级 {count}' for level, count in result['preference_levels'].items()))
    if not result['labels']:
        lines.append('还没有审美标签。选择 2「有些像 · 不喜欢」后可补充原因。')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project')
    parser.add_argument('--json', dest='json_out')
    args = parser.parse_args()
    result = report(args.project)
    print(text(result))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
