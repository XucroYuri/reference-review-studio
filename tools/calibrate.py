"""Measure whether automatic evidence agrees with human review labels, without acting as a gate."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.review_history import annotate_legacy_undo

K = 6  # ordinal categories 0..5
LIKENESS_THRESHOLDS = range(1, K)


def weight(first, second):
    return ((first - second) ** 2) / ((K - 1) ** 2)


def weighted_kappa(matrix):
    total = sum(map(sum, matrix))
    if not total:
        return None
    rows = [sum(row) / total for row in matrix]
    columns = [sum(matrix[row][column] for row in range(K)) / total for column in range(K)]
    observed = sum(matrix[first][second] * weight(first, second) for first in range(K) for second in range(K)) / total
    expected = sum(weight(first, second) * rows[first] * columns[second]
                   for first in range(K) for second in range(K))
    return round(1 - observed / expected, 4) if expected > 1e-12 else None


def rating_source(row, fallback=None):
    """Older desks identified autofill and explicit adoption through reviewer and note."""
    if row.get('source') in ('human', 'system', 'adopted_ai'):
        return row['source']
    note = row.get('note') or ''
    if row.get('reviewer') == '系统' or note == '系统默认 · AI 建议':
        return 'system'
    if isinstance(note, str) and note.startswith('采用 AI 建议'):
        return 'adopted_ai'
    return rating_source(fallback) if fallback else 'human'


def latest_decisions(changes, key, current):
    history = [dict(row) for row in changes]
    annotate_legacy_undo(history, current)
    latest = {key(change): change for change in history
              if not change.get('undone_by') and not change.get('undo_of')}
    return {identity: change for identity, change in latest.items() if not change.get('legacy_ambiguous')}


def pairs_for(export):
    """Pair independent current human stars with evidence recorded at that decision."""
    human = export.get('human', {})
    latest = latest_decisions(export.get('changes', []), lambda row: (row['item'], row['dimension']), human)
    paired = defaultdict(list)
    for item, rows in human.items():
        for dimension, row in rows.items():
            change = latest.get((item, dimension), {})
            if (dimension not in export.get('dimensions', {}) or row.get('state') != 'rated'
                    or rating_source(row, change) != 'human'):
                continue
            automatic = change.get('automatic')
            score = automatic.get('score') if isinstance(automatic, dict) else None
            star = row.get('score')
            if type(score) is int and 0 <= score < K and type(star) is int and 0 <= star < K:
                paired[dimension].append((item, score, star, automatic.get('method', '')))
    return paired


def dimension_report(dimension, label, rows, min_pairs):
    matrix = [[0] * K for _ in range(K)]
    for _, automatic, human, _ in rows:
        matrix[automatic][human] += 1
    count = len(rows)
    deltas = [human - automatic for _, automatic, human, _ in rows]
    exact = sum(matrix[i][i] for i in range(K)) / count
    within = sum(matrix[i][j] for i in range(K) for j in range(K) if abs(i - j) <= 1) / count
    report = dict(
        dimension=dimension, label=label, pairs=count, confusion=matrix,
        exact_agreement=round(exact, 4), within_one=round(within, 4),
        mean_human_minus_ai=round(statistics.mean(deltas), 3),
        mae=round(statistics.mean(abs(delta) for delta in deltas), 3),
        weighted_kappa=weighted_kappa(matrix),
        mapping=[],
        status='insufficient' if count < min_pairs else 'experimental')
    for automatic in range(K):
        humans = [human for _, score, human, _ in rows if score == automatic]
        if not humans:
            continue
        report['mapping'].append(dict(
            ai_score=automatic, samples=len(humans),
            human_median=round(statistics.median(humans), 1),
            human_mean=round(statistics.mean(humans), 2),
            distribution={str(score): humans.count(score) for score in sorted(set(humans))},
            reliable=len(humans) >= min_pairs))
    report['methods'] = dict(Counter(method for _, _, _, method in rows if method))
    return report


def likeness_report(export, min_pairs):
    current = {item: {'likeness': row} for item, row in export.get('likeness', {}).items()}
    latest = latest_decisions(export.get('likeness_changes', []), lambda row: row['item'], current)
    rows = []
    for item, decision in export.get('likeness', {}).items():
        change = latest.get(item, {})
        if decision.get('decision') not in ('yes', 'no') or rating_source(decision, change) != 'human':
            continue
        automatic = change.get('automatic')
        face = automatic.get('face') if isinstance(automatic, dict) else None
        score = face.get('score') if isinstance(face, dict) else None
        if type(score) is int and 0 <= score < K:
            rows.append((item, score, decision['decision']))
    thresholds = []
    for threshold in LIKENESS_THRESHOLDS:
        tp = sum(1 for _, score, decision in rows if score >= threshold and decision == 'yes')
        fp = sum(1 for _, score, decision in rows if score >= threshold and decision == 'no')
        tn = sum(1 for _, score, decision in rows if score < threshold and decision == 'no')
        fn = sum(1 for _, score, decision in rows if score < threshold and decision == 'yes')
        sensitivity = tp / (tp + fn) if tp + fn else None
        specificity = tn / (tn + fp) if tn + fp else None
        balanced = round((sensitivity + specificity) / 2, 4) if sensitivity is not None and specificity is not None else None
        thresholds.append(dict(threshold=threshold, tp=tp, fp=fp, tn=tn, fn=fn,
                               accuracy=round((tp + tn) / len(rows), 4) if rows else None,
                               balanced_accuracy=balanced,
                               reliable=len(rows) >= min_pairs and (tp + fn) > 0 and (tn + fp) > 0))
    reliable = [row for row in thresholds if row['reliable'] and row['balanced_accuracy'] is not None]
    best = max(reliable, key=lambda row: row['balanced_accuracy']) if reliable else None
    return dict(pairs=len(rows), thresholds=thresholds,
                suggestion=dict(threshold=best['threshold'], balanced_accuracy=best['balanced_accuracy'])
                if best else None,
                status='insufficient' if len(rows) < min_pairs else 'exploratory')


def calibrate(export, min_pairs=5):
    pairs = pairs_for(export)
    dimensions = export.get('dimensions', {})
    reports = []
    for dimension, (label, _) in dimensions.items():
        rows = pairs.get(dimension, [])
        if not rows:
            continue
        reports.append(dimension_report(dimension, label, rows, min_pairs))
    warnings = []
    if all(report['status'] == 'insufficient' for report in reports):
        warnings.append('没有任何维度达到最小配对样本，当前只能看方法是否被骗过，不能改门槛')
    if not reports:
        warnings.append('导出里没有「人工星级 + 评审时 AI 证据」的配对记录')
    likeness = likeness_report(export, min_pairs)
    if likeness['status'] == 'insufficient':
        warnings.append('像/不像与面部证据的配对不足，阈值建议不可用于训练准入')
    return dict(schema=1, source=export.get('schema'), min_pairs=min_pairs,
                dimensions=reports, likeness=likeness, warnings=warnings)


def summarize(result):
    lines = []
    for report in result['dimensions']:
        lines.append(f"{report['label']}({report['dimension']}): 配对 {report['pairs']}，完全一致 {report['exact_agreement']:.0%}，"
                     f"±1 内 {report['within_one']:.0%}，平均偏差 {report['mean_human_minus_ai']:+.2f} 星，"
                     f"加权 kappa {report['weighted_kappa']}，{report['status']}")
        for row in report['mapping']:
            if row['samples'] >= 2:
                lines.append(f"  AI {row['ai_score']}★ → 人工中位 {row['human_median']}★（n={row['samples']}"
                             f"{'，可用' if row['reliable'] else '，样本不足'}）")
    likeness = result['likeness']
    lines.append(f"像/不像配对 {likeness['pairs']} 条，{likeness['status']}")
    if likeness['suggestion']:
        lines.append(f"  探索性最佳阈值 face ≥ {likeness['suggestion']['threshold']}，平衡准确率 {likeness['suggestion']['balanced_accuracy']}（不可用于训练准入）")
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path, help='JSON from /api/export')
    parser.add_argument('--out', type=Path, help='Write the JSON report here')
    parser.add_argument('--min-pairs', type=int, default=5)
    args = parser.parse_args()
    if args.min_pairs < 2:
        parser.error('At least two paired samples are needed for a report')
    export = json.loads(args.export.read_text(encoding='utf-8'))
    result = calibrate(export, args.min_pairs)
    print(summarize(result))
    for warning in result['warnings']:
        print('注意:', warning)
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'写入 {args.out}')


if __name__ == '__main__':
    main()
