"""Measure label stability from blind re-check decisions."""
import argparse
import json
from pathlib import Path

K = 6


def compare_rows(rows):
    pairs = []
    for row in rows:
        before, after = row.get('previous_score'), row.get('score')
        if row.get('state') != 'rated' or row.get('previous_state') != 'rated':
            continue
        if type(before) is not int or type(after) is not int:
            continue
        if not 0 <= before < K or not 0 <= after < K:
            continue
        pairs.append((before, after))
    return pairs


def agreement(pairs):
    if not pairs:
        return None
    deltas = [after - before for before, after in pairs]
    exact = sum(1 for before, after in pairs if before == after) / len(pairs)
    within = sum(1 for before, after in pairs if abs(before - after) <= 1) / len(pairs)
    return dict(pairs=len(pairs), exact_agreement=round(exact, 4), within_one=round(within, 4),
                mean_drift=round(sum(deltas) / len(deltas), 3),
                distribution={f'{before}->{after}': pairs.count((before, after))
                              for before, after in sorted(set(pairs))})


def summarize(export):
    dimensions = {}
    state_changes = []
    rechecks = [row for row in export.get('changes', [])
                if row.get('recheck') and not row.get('undone_by') and not row.get('undo_of')]
    for row in rechecks:
        if row.get('state') == 'rated' and row.get('previous_state') == 'rated':
            dimensions.setdefault(row['dimension'], []).append(row)
        else:
            state_changes.append(dict(item=row['item'], dimension=row['dimension'],
                                      before=row.get('previous_state'), after=row.get('state')))
    report = {'dimensions': []}
    for dimension, rows in sorted(dimensions.items()):
        result = agreement(compare_rows(rows))
        if result is None:
            continue
        result['dimension'] = dimension
        label = '五级偏好' if dimension == 'preference' else dimension
        result['label'] = export.get('dimensions', {}).get(dimension, [label])[0]
        report['dimensions'].append(result)
    liked = [row for row in export.get('likeness_changes', [])
             if row.get('recheck') and not row.get('undone_by') and not row.get('undo_of')]
    decisions = [(row.get('previous_decision'), row.get('decision')) for row in liked
                 if row.get('previous_decision') in ('yes', 'no', 'pending')
                 and row.get('decision') in ('yes', 'no', 'pending')]
    report['likeness'] = dict(pairs=len(decisions),
                              agreements={f'{before}->{after}': decisions.count((before, after))
                                          for before, after in sorted(set(decisions))},
                              exact_agreement=round(sum(1 for b, a in decisions if a == b) / len(decisions), 4)
                              if decisions else None)
    report['state_changes'] = state_changes
    report['recheck_rows'] = len(rechecks) + len(liked)
    return report


def text(report):
    lines = [f"复核行 {report['recheck_rows']} 条"]
    for row in report['dimensions']:
        lines.append(f"{row['label']}({row['dimension']}): 配对 {row['pairs']}，完全一致 {row['exact_agreement']:.0%}，"
                     f"±1 内 {row['within_one']:.0%}，平均漂移 {row['mean_drift']:+.2f} 星")
        for pattern, count in row['distribution'].items():
            lines.append(f'  {pattern}: {count} 次')
    likeness = report['likeness']
    if likeness['pairs']:
        lines.append(f"像/不像复核 {likeness['pairs']} 条，完全一致 {likeness['exact_agreement']:.0%}")
        for pattern, count in likeness['agreements'].items():
            lines.append(f'  {pattern}: {count} 次')
    else:
        lines.append('像/不像复核：还没有记录')
    if report['state_changes']:
        lines.append(f"状态变化 {len(report['state_changes'])} 条（如 待审→不适用）")
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    export = json.loads(args.export.read_text(encoding='utf-8'))
    report = summarize(export)
    print(text(report))
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
