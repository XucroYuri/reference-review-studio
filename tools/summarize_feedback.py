"""Summarize reviewer corrections by batch and dimension for the next iteration."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean


def summarize(export):
    dimensions = export['dimensions']
    items = {r['id']: r for r in export['items']}
    evidence_at_review = {(c['item'], c['dimension']): c['automatic'] for c in export['changes']}
    groups = defaultdict(lambda: {'reviewed': 0, 'not_applicable': 0, 'paired': 0, 'lowered': 0,
                                  'raised': 0, 'low_human': [], 'notes': [], 'deltas': []})
    for item, rows in export['human'].items():
        if item not in items:
            continue
        sample = items[item]
        for dim, row in rows.items():
            if dim not in dimensions:
                continue  # aesthetic preference is a separate axis, not a similarity dimension
            if row['state'] == 'pending':
                continue
            aggregate = groups[sample['batch'], dim]
            if row['state'] == 'not_applicable':
                aggregate['not_applicable'] += 1
                continue
            score = row['score']
            aggregate['reviewed'] += 1
            if row.get('note'):
                aggregate['notes'].append({'item': item, 'human': score, 'note': row['note']})
            if score <= 2:
                aggregate['low_human'].append(item)
            # Compare to the model revision shown when the reviewer acted.
            evidence = evidence_at_review.get((item, dim))
            if evidence is not None and type(evidence.get('score')) is int:
                delta = score - evidence['score']
                aggregate['paired'] += 1
                aggregate['lowered'] += delta < 0
                aggregate['raised'] += delta > 0
                aggregate['deltas'].append(delta)
    result = []
    for (batch, dim), row in sorted(groups.items()):
        deltas = row.pop('deltas')
        result.append(dict(batch=batch, dimension=dim, label=dimensions[dim][0], **row,
                           mean_human_minus_ai=round(mean(deltas), 3) if deltas else None))
    return result


def summarize_likeness(export):
    items = {r['id']: r for r in export['items']}
    last = {r['item']: r['automatic'] for r in export.get('likeness_changes', [])}
    groups = defaultdict(lambda: {'yes': 0, 'no': 0, 'pending': 0, 'disagreements': []})
    for item, row in export.get('likeness', {}).items():
        if item not in items:
            continue
        sample = items[item]
        group = groups[sample['batch'], sample['role']]
        decision = row['decision']
        group[decision] += 1
        face = (last.get(item) or {}).get('face')
        score = face.get('score') if face else None
        if decision != 'pending' and type(score) is int and ((score >= 3) != (decision == 'yes')):
            group['disagreements'].append({'item': item, 'decision': decision, 'face_ai_score': score,
                                           'note': row['note']})
    return [dict(batch=batch, role=role, **metrics) for (batch, role), metrics in sorted(groups.items())]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('export', type=Path)
    args = p.parse_args()
    export = json.loads(args.export.read_text())
    print(json.dumps({'dimensions': summarize(export), 'likeness': summarize_likeness(export)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
