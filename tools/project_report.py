"""Report review, evidence and dataset readiness for a review project."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.build_dataset import load_project, review_exclusion, unstable_likeness
from tools.calibrate import pairs_for, rating_source

DEFAULT_MIN_SCORES = {'artifacts': 3}
DIMENSIONS = ('face', 'upper_body', 'waist_hips', 'legs', 'pose', 'expression',
              'wardrobe', 'framing', 'scene', 'artifacts', 'prompt')


def read_project(project):
    return load_project(project, include_evidence=True)


def report(project, min_scores=None, min_pairs=5):
    min_scores = dict(DEFAULT_MIN_SCORES if min_scores is None else min_scores)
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
        if likeness and likeness.get('state') == 'rated' and likeness.get('score') in (0, 1):
            row['judged'] += 1
            judged += 1
            if likeness.get('score') == 1:
                yes += 1
                if review_exclusion(item, decisions, {'min_scores': min_scores}) is None:
                    pass_gate += 1
                    if any(rating_source(decisions[dim]) == 'system' for dim in min_scores):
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
                if rating_source(value) == 'system':
                    system_rated[dimension] += 1
    coverage = {}
    for dimension in dimensions:
        bodies = [auto[key][dimension] for key in auto if key in known and isinstance(auto[key], dict)
                  and isinstance(auto[key].get(dimension), dict)]
        coverage[dimension] = dict(items=len(bodies),
                                   scored=sum(1 for body in bodies if type(body.get('score')) is int))
    evidence_items = sum(1 for key in auto if key in known)
    current = {item: rows for item, rows in ratings.items() if item in known}
    pairs = pairs_for(dict(dimensions=dimensions, human=current, changes=changes))
    calibration = {dimension: len(rows) for dimension, rows in pairs.items()}
    rechecks = [change for change in changes if change['item'] in known and change.get('recheck')
                and not change.get('undone_by') and not change.get('undo_of')]
    flips = unstable_likeness(rechecks)
    recheck_rows = len(rechecks)
    checked = {row['item'] for row in rechecks if row.get('state') == 'rated'
               and row['dimension'] in ('likeness', 'preference')}
    warnings = []
    if judged == 0:
        warnings.append('还没有任何整体判断，先评审再谈数据集')
    if yes and not pass_gate:
        warnings.append('已判定像的样片均未通过评审标签筛选，请检查审美标记、维度适用性和星级要求')
    weak = [key for key, value in coverage.items() if value['items'] == 0]
    if weak:
        warnings.append('没有自动证据的维度：' + '、'.join(weak))
    if not calibration:
        warnings.append('还没有独立人工与 AI 星级的配对，暂不能校准 AI')
    if recheck_rows and len(checked) < min_pairs:
        warnings.append(f'完成整体盲复核的样片共 {len(checked)} 项，不足以判断稳定性')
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
                gate=dict(advisory=True, min_scores=min_scores, likeness_yes=yes, pass_gate=pass_gate,
                          system_default_items=system_gate_items),
                calibration_pairs=dict(calibration), recheck=dict(rows=recheck_rows, completed_items=len(checked), flipped_items=sorted(flips)),
                warnings=warnings)


def text(result):
    lines = [f"项目 {result['project']}：{result['items']} 项，已判断 {result['judged']}，像 {result['likeness_yes']}，"
             f"按评审标签预计通过 {result['gate']['pass_gate']}（{result['gate']['min_scores']}）"]
    lines.append('证据覆盖：' + '，'.join(
        f"{dim} 证据 {value['items']}（可评分 {value['scored']}）" if value['scored']
        else f"{dim} 证据 {value['items']}（无星级建议）"
        for dim, value in result['coverage'].items()))
    lines.append('批次进度：' + '，'.join(
        f"{batch} 判断 {row['judged']}/{row['total']}，证据 {row['evidence']}/{row['total']}"
        for batch, row in result['batches'].items()))
    if result['calibration_pairs']:
        lines.append('独立人工校准配对：' + '，'.join(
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
