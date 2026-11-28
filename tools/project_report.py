"""Report review, evidence and dataset readiness for a review project."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sqlite3

DEFAULT_MIN_SCORES = {'artifacts': 3}
DIMENSIONS = ('face', 'upper_body', 'waist_hips', 'legs', 'pose', 'expression',
              'wardrobe', 'framing', 'scene', 'artifacts', 'prompt')


def read_project(project):
    root = Path(project).resolve()
    data = json.loads((root / 'project.json').read_text(encoding='utf-8'))
    auto_path = root / 'auto.json'
    auto = json.loads(auto_path.read_text(encoding='utf-8')) if auto_path.is_file() else {}
    ratings, changes = {}, []
    db_path = root / 'reviews.sqlite3'
    if db_path.is_file():
        with sqlite3.connect(db_path) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'ratings' in tables:
                columns = {row[1] for row in conn.execute('PRAGMA table_info(ratings)')}
                reviewer = ',reviewer' if 'reviewer' in columns else ''
                query = 'SELECT item,dimension,score,note,state' + reviewer + ' FROM ratings'
                for row in conn.execute(query):
                    ratings.setdefault(row[0], {})[row[1]] = dict(
                        score=row[2], note=row[3], state=row[4], reviewer=row[5] if reviewer else '')
            if 'changes' in tables:
                columns = {row[1] for row in conn.execute('PRAGMA table_info(changes)')}
                has_recheck = 'recheck' in columns
                select = 'item,dimension,score,previous_score,state,previous_state,automatic' + (
                    ',recheck' if has_recheck else '')
                for row in conn.execute(f'SELECT {select} FROM changes ORDER BY id'):
                    automatic = row[6]
                    if isinstance(automatic, str) and automatic:
                        try:
                            automatic = json.loads(automatic)
                        except ValueError:
                            automatic = None
                    changes.append(dict(item=row[0], dimension=row[1], score=row[2], previous_score=row[3],
                                        state=row[4], previous_state=row[5], automatic=automatic,
                                        recheck=bool(row[7]) if has_recheck else False))
    return root, data, auto, ratings, changes


def report(project, min_scores=None, min_pairs=5):
    min_scores = dict(min_scores or DEFAULT_MIN_SCORES)
    root, data, auto, ratings, changes = read_project(project)
    items = data['items']
    known = {item['id'] for item in items}
    dimensions = list(data.get('dimensions') or DIMENSIONS)
    batches = defaultdict(lambda: dict(total=0, judged=0, evidence=0))
    judged = yes = pass_gate = 0
    dimension_rated = defaultdict(int)
    system_rated = defaultdict(int)
    aesthetic_dislikes = []
    aesthetic_reasons = defaultdict(int)
    preference_levels = defaultdict(int)
    system_gate_items = 0
    evidence_ids = {key for key in auto if key in known}
    for item in items:
        row = batches[item.get('batch', '')]
        row['total'] += 1
        if item['id'] in evidence_ids:
            row['evidence'] += 1
        decisions = ratings.get(item['id'], {})
        likeness = decisions.get('likeness')
        if likeness and likeness.get('state') != 'pending':
            row['judged'] += 1
            judged += 1
            if likeness.get('score') == 1:
                yes += 1
                if all((decisions.get(dim) or {}).get('score', -1) >= floor for dim, floor in min_scores.items()):
                    pass_gate += 1
                    if any((decisions.get(dim) or {}).get('reviewer') == '系统' for dim in min_scores):
                        system_gate_items += 1
        aesthetic = decisions.get('aesthetic')
        if aesthetic and aesthetic.get('state') == 'rated' and aesthetic.get('score') == 0:
            reason = aesthetic.get('note') or '其他'
            aesthetic_dislikes.append(dict(id=item['id'], batch=item.get('batch', ''),
                                           role=item.get('role', ''), reason=reason))
            aesthetic_reasons[reason] += 1
        preference = decisions.get('preference')
        if preference and type(preference.get('score')) is int:
            preference_levels[preference['score']] += 1
        for dimension, value in decisions.items():
            if dimension in ('aesthetic', 'preference'):
                continue
            if value.get('state') == 'rated':
                dimension_rated[dimension] += 1
                if value.get('reviewer') == '系统':
                    system_rated[dimension] += 1
    coverage = {}
    for dimension in dimensions:
        bodies = [auto[key][dimension] for key in auto if key in known and isinstance(auto[key], dict)
                  and isinstance(auto[key].get(dimension), dict)]
        coverage[dimension] = dict(items=len(bodies),
                                   scored=sum(1 for body in bodies if type(body.get('score')) is int))
    evidence_items = sum(1 for key in auto if key in known)
    latest = {}
    for change in changes:
        latest[(change['item'], change['dimension'])] = change.get('automatic')
    calibration = defaultdict(int)
    for item, rows in ratings.items():
        if item not in known:
            continue
        for dimension, value in rows.items():
            automatic = latest.get((item, dimension))
            score = automatic.get('score') if isinstance(automatic, dict) else None
            if value.get('state') == 'rated' and value.get('reviewer') != '系统' and type(score) is int:
                calibration[dimension] += 1
    flips = {change['item'] for change in changes
             if change.get('recheck') and change.get('dimension') == 'likeness'
             and change.get('state') == 'rated' and change.get('previous_state') == 'rated'
             and change.get('score') != change.get('previous_score')}
    recheck_rows = sum(1 for change in changes if change.get('recheck'))
    warnings = []
    if judged == 0:
        warnings.append('还没有任何整体判断，先评审再谈数据集')
    if yes and not pass_gate:
        warnings.append('已批准样片里没有一条满足默认星级门槛（瑕疵 >= %.1f）' % min_scores.get('artifacts', 0))
    weak = [key for key, value in coverage.items() if value['items'] == 0]
    if weak:
        warnings.append('没有自动证据的维度：' + '、'.join(weak))
    if not calibration:
        warnings.append('没有「人工星级 + AI 证据」配对，校准和偏好方向尚不可用')
    if recheck_rows and recheck_rows < min_pairs:
        warnings.append(f'复核记录只有 {recheck_rows} 条，不足以判断稳定性')
    if flips:
        warnings.append(f'{len(flips)} 项盲复核翻转了像/不像，需要第三条判断或重审')
    if system_gate_items:
        warnings.append(f'{system_gate_items} 条通过门槛的样片使用了系统默认分；需要纯人工门槛时配置 generated.require_human')
    human_rated = {dim: dimension_rated[dim] - system_rated.get(dim, 0) for dim in dimension_rated}
    return dict(project=data.get('title', ''), path=str(root), items=len(items), judged=judged,
                likeness_yes=yes, dimension_rated=dict(dimension_rated), human_rated=human_rated,
                system_rated=dict(system_rated),
                evidence_items=evidence_items, coverage=coverage, batches=dict(sorted(batches.items())),
                aesthetic=dict(total=len(aesthetic_dislikes), reasons=dict(sorted(aesthetic_reasons.items())),
                               items=aesthetic_dislikes),
                preference=dict(levels=dict(sorted(preference_levels.items())),
                                total=sum(preference_levels.values())),
                gate=dict(min_scores=min_scores, likeness_yes=yes, pass_gate=pass_gate,
                          system_default_items=system_gate_items),
                calibration_pairs=dict(calibration), recheck=dict(rows=recheck_rows, flipped_items=sorted(flips)),
                warnings=warnings)


def text(result):
    lines = [f"项目 {result['project']}：{result['items']} 项，已判断 {result['judged']}，像 {result['likeness_yes']}，"
             f"默认门槛通过 {result['gate']['pass_gate']}（{result['gate']['min_scores']}）"]
    lines.append('证据覆盖：' + '，'.join(
        f"{dim} 证据 {value['items']}（可评分 {value['scored']}）" if value['scored']
        else f"{dim} 证据 {value['items']}（无星级建议）"
        for dim, value in result['coverage'].items()))
    lines.append('批次进度：' + '，'.join(
        f"{batch} 判断 {row['judged']}/{row['total']}，证据 {row['evidence']}/{row['total']}"
        for batch, row in result['batches'].items()))
    if result['calibration_pairs']:
        lines.append('校准配对（不含系统默认）：' + '，'.join(
            f'{dim} {n}' for dim, n in sorted(result['calibration_pairs'].items())))
    else:
        lines.append('校准配对：0（还不能校准 AI）')
    if result['system_rated']:
        lines.append('系统默认分：' + '，'.join(
            f'{dim} {n}' for dim, n in sorted(result['system_rated'].items())))
    if result['aesthetic']['total']:
        lines.append('审美不喜欢：{} 条（{}）'.format(result['aesthetic']['total'],
                    '，'.join(f'{reason} {n}' for reason, n in result['aesthetic']['reasons'].items())))
    if result['preference']['total']:
        lines.append('五级偏好：' + '，'.join(f'{level}级 {n}' for level, n in result['preference']['levels'].items()))
    lines.append(f"复核：{result['recheck']['rows']} 行，翻转像/不像 {len(result['recheck']['flipped_items'])} 项")
    for warning in result['warnings']:
        lines.append('注意：' + warning)
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--json', type=Path)
    parser.add_argument('--min-pairs', type=int, default=5)
    parser.add_argument('--min-score', action='append', default=[])
    args = parser.parse_args()
    min_scores = dict(DEFAULT_MIN_SCORES)
    for entry in args.min_score:
        key, _, value = entry.partition('=')
        min_scores[key] = int(value)
    result = report(args.project, min_scores=min_scores, min_pairs=args.min_pairs)
    print(text(result))
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
