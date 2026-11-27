"""Check whether generated bodies follow the role profile or the pose reference.

Builds a fuzzy body vector per image from archetype probabilities, then compares
each generated image with its role's real centroid and with the pose reference's
own body profile. High similarity to pose references alongside low similarity to
the role profile indicates the pose guide is leaking its body instead.
"""
import argparse
from collections import defaultdict
import json
from math import sqrt
from pathlib import Path

DIMENSIONS = ('head_body', 'silhouette', 'curvature', 'leg_torso', 'frame')


def vector(profile):
    values = []
    for dim in DIMENSIONS:
        values.extend(profile[dim]['probabilities'])
    return values


def mean(vectors):
    return [sum(column) / len(vectors) for column in zip(*vectors)]


def cosine(a, b):
    na, nb = sqrt(sum(x * x for x in a)), sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def pairwise(centroids):
    names = sorted(centroids)
    return [(a, b, round(cosine(centroids[a], centroids[b]), 4))
            for i, a in enumerate(names) for b in names[i + 1:]]


def pose_breakdown(generated):
    """Compare same-pose/different-role pairs with same-role/different-pose pairs."""
    import re
    images = []
    for role, group in generated.items():
        for row in group.get('images') or []:
            match = re.search(r'pose_([A-Za-z0-9]+?)_\d+\.', Path(row['path']).name)
            if match and row.get('profile'):
                images.append((role, match.group(1), vector(row['profile'])))
    within_pose, within_role = [], []
    for i, (role_a, pose_a, vec_a) in enumerate(images):
        for role_b, pose_b, vec_b in images[i + 1:]:
            if role_a != role_b and pose_a == pose_b:
                within_pose.append(cosine(vec_a, vec_b))
            elif role_a == role_b and pose_a != pose_b:
                within_role.append(cosine(vec_a, vec_b))
    def summary(values):
        return dict(pairs=len(values), mean=round(sum(values) / len(values), 4)) if values else None
    return dict(within_pose_across_roles=summary(within_pose),
                within_role_across_poses=summary(within_role))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--profiles', required=True, type=Path)
    ap.add_argument('--out', type=Path)
    a = ap.parse_args()
    data = json.loads(a.profiles.read_text(encoding='utf-8'))
    real = {}
    for role, group in data['roles'].items():
        rows = group.get('raw') or []
        if rows:
            real[role] = mean([vector(row['profile']) for row in rows])
    generated = data.get('generated', {})
    result = {'roles': {}, 'generated': {}, 'separation': {}, 'pose_leakage': {}}
    gen_centroids = {}
    for role, group in generated.items():
        images = group.get('images') or []
        vecs = [vector(row['profile']) for row in images if row.get('profile')]
        if not vecs:
            continue
        gen_centroids[role] = mean(vecs)
        result['generated'][role] = dict(images=len(vecs),
                                         cosine_to_own_role=round(cosine(gen_centroids[role], real[role]), 4) if role in real else None,
                                         top={dim: group['profile'][dim]['top_text'] for dim in DIMENSIONS
                                              if dim in group['profile']})
    if real:
        result['separation']['real'] = pairwise(real)
        if gen_centroids:
            result['separation']['generated'] = pairwise(gen_centroids)
    pose = data.get('pose_refs', {}).get('images') or []
    pose_vectors = [vector(row['profile']) for row in pose]
    if pose_vectors and gen_centroids:
        pose_centroid = mean(pose_vectors)
        result['pose_leakage'] = dict(
            pose_reference_profile={dim: data['pose_refs']['profile'][dim]['top_text']
                                    for dim in DIMENSIONS if dim in data['pose_refs']['profile']},
            cosine_generated_to_pose=round(cosine(mean(list(gen_centroids.values())), pose_centroid), 4))
        for role, centroid in gen_centroids.items():
            if role in real:
                result['pose_leakage'][role] = dict(
                    to_pose_reference=round(cosine(centroid, pose_centroid), 4),
                    to_real_role=round(cosine(centroid, real[role]), 4))
    if generated:
        result['pose_vs_role'] = pose_breakdown(generated)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        a.out.write_text(text + '\n', encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
