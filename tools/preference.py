"""Fit per-character preference directions from explicit human yes/no judgments."""
import argparse
from collections import defaultdict
import json
from math import sqrt
from pathlib import Path


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def avg(rows):
    return [sum(values) / len(rows) for values in zip(*rows)]


def unit(vector):
    norm = sqrt(dot(vector, vector))
    if norm <= 1e-12:
        return None
    return [value / norm for value in vector]


def fit(export, embeddings, minimum, holdout_batch=None):
    items = export['items']
    labels = export.get('likeness', {})
    vectors = {key: unit(v) for key, v in embeddings['vectors'].items()}
    sizes = {len(v) for v in vectors.values() if v}
    if len(sizes) != 1:
        raise ValueError('Provide a single non-empty embedding space')
    groups = defaultdict(list)
    for item in items:
        groups[item['role'], item.get('version', '')].append(item)
    results = []
    for (role, version), group in sorted(groups.items()):
        train = {'yes': [], 'no': []}
        for item in group:
            key = item['id']
            label = labels.get(key, {}).get('decision')
            if label in train and vectors.get(key) and (holdout_batch is None or item['batch'] != holdout_batch):
                train[label].append(vectors[key])
        counts = {key: len(values) for key, values in train.items()}
        result = dict(role=role, version=version, training=counts)
        results.append(result)
        if min(counts.values()) < minimum:
            result['status'] = 'insufficient_feedback'
            continue
        yes, no = avg(train['yes']), avg(train['no'])
        direction = unit([a - b for a, b in zip(yes, no)])
        if direction is None:
            result['status'] = 'no_separable_direction'
            continue
        midpoint = dot(direction, [(a + b) / 2 for a, b in zip(yes, no)])
        ranked = []
        correct, evaluated = defaultdict(int), defaultdict(int)
        for item in group:
            key = item['id']
            vector = vectors.get(key)
            if not vector:
                continue
            margin = dot(direction, vector) - midpoint
            decision = labels.get(key, {}).get('decision', 'pending')
            if holdout_batch is not None and item['batch'] == holdout_batch and decision in train:
                evaluated[decision] += 1
                correct[decision] += (margin >= 0) == (decision == 'yes')
            if decision == 'pending':
                ranked.append(dict(item=key, batch=item['batch'], preference_margin=round(margin, 7),
                                   face_evidence=export.get('automatic', {}).get(key, {}).get('face')))
        result.update(status='experimental', direction=direction, midpoint=midpoint,
                      candidates=sorted(ranked, key=lambda r: -r['preference_margin']))
        if holdout_batch is not None:
            result['holdout'] = dict(batch=holdout_batch, count=dict(evaluated), correct=dict(correct))
            if all(evaluated[label] for label in train):
                result['holdout']['balanced_accuracy'] = round(sum(correct[k]/evaluated[k] for k in train)/2, 4)
    return dict(schema=1, model=embeddings['model'], feature=embeddings['feature'], groups=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--feedback', required=True, type=Path)
    parser.add_argument('--vectors', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--min-per-label', type=int, default=3)
    parser.add_argument('--holdout-batch')
    args = parser.parse_args()
    if args.min_per_label < 2:
        parser.error('Use at least two judgments per label')
    feedback = json.loads(args.feedback.read_text(encoding='utf-8'))
    vectors = json.loads(args.vectors.read_text(encoding='utf-8'))
    result = fit(feedback, vectors, args.min_per_label, args.holdout_batch)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f'{sum(g["status"] == "experimental" for g in result["groups"])} directions from {len(result["groups"])} groups')


if __name__ == '__main__':
    main()
