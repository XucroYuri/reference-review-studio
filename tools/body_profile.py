"""Fuzzy body-profile mapping with a local multimodal embedding model.

Ranks real photos against descriptive body archetypes, then aggregates a per-role
profile and emits framing-aware prompt fragments. Designed for EmbeddingGemma 2.
"""
import argparse
import json
import math
import os
import random
from pathlib import Path

ARCHETYPES = {
    'head_body': [
        '约5.5到6头身的娇小身材比例',
        '约6.5头身的中等身材比例',
        '约7头身的匀称身材比例',
        '约7.5头身的修长身材比例',
        '约8头身或以上的超模身材比例',
    ],
    'silhouette': [
        '肩宽明显大于胯宽的倒三角体型',
        '肩宽与胯宽接近的H型直筒体型',
        '胯宽明显大于肩宽的梨形体型',
        '肩胯接近且腰部明显内收的沙漏型体型',
    ],
    'curvature': [
        '胸部与臀部丰满、身体曲线明显的体型',
        '曲线中等、自然匀称的体型',
        '纤细骨感、身体曲线平缓的体型',
        '体格结实、带有肌肉感的体型',
    ],
    'leg_torso': [
        '腿部明显偏长、腰线较高的体型',
        '腿身比中等、上下身均衡的体型',
        '腿部偏短、腰线较低的体型',
    ],
    'frame': [
        '骨架纤细、窄肩薄背的体型',
        '骨架中等的体型',
        '骨架较大、肩背宽阔的体型',
    ],
}
FRAMING_TEXT = {
    'full': '全身站姿照片，人物从头到脚完整入镜，可以看到完整的身体比例',
    'half': '半身照片，只拍到腰部以上或大腿以上，看不到完整的腿和脚',
    'close': '肩部以上的人像特写，只看到面部与颈部',
}
DIMENSION_LABELS = {'head_body': '头身比', 'silhouette': '肩髋轮廓', 'curvature': '三围曲线',
                    'leg_torso': '腿身比', 'frame': '骨架'}
FRAMING_USE = {
    'close': (),
    'upper': ('frame',),
    'medium': ('frame', 'silhouette', 'curvature'),
    'full': ('head_body', 'frame', 'silhouette', 'curvature', 'leg_torso'),
}


def softmax(values, scale=12.0):
    top = max(values)
    exps = [math.exp((v - top) * scale) for v in values]
    total = sum(exps)
    return [e / total for e in exps]


def collect(root, limit=120):
    files = [os.path.join(d, n) for d, _, names in os.walk(root) for n in names
             if n.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
    files.sort()
    if len(files) <= limit:
        return files
    stride = len(files) / limit
    return [files[min(len(files) - 1, int(i * stride))] for i in range(limit)]


def profile_for_image(embedding, texts):
    import numpy as np
    out = {}
    for dim, options in texts.items():
        sims = [float(np.dot(embedding, t)) for t in options]
        probs = softmax(sims)
        best = max(range(len(options)), key=lambda i: probs[i])
        out[dim] = dict(choice=best, text=options[best], confidence=round(probs[best], 3),
                        probabilities=[round(p, 3) for p in probs])
    return out


def aggregate(rows):
    result = {}
    for dim, options in ARCHETYPES.items():
        counts = [0] * len(options)
        conf = [0.0] * len(options)
        for row in rows:
            choice = row['profile'][dim]['choice']
            counts[choice] += 1
            conf[choice] += row['profile'][dim]['confidence']
        total = sum(counts) or 1
        ranked = sorted(range(len(options)), key=lambda i: -counts[i])
        result[dim] = dict(options=options,
                           share=[round(c / total, 3) for c in counts],
                           mean_confidence=[round((conf[i] / counts[i] if counts[i] else 0), 3) for i in range(len(options))],
                           top=ranked[0], top_text=options[ranked[0]], top_share=round(counts[ranked[0]] / total, 3))
    return result


def describe(profile, framing):
    parts = []
    for dim in FRAMING_USE[framing]:
        top = profile[dim]
        parts.append(f'{DIMENSION_LABELS[dim]}：{top["top_text"]}')
    return '；'.join(parts)


def _json_default(value):
    if hasattr(value, 'tolist'):
        return value.tolist()
    if isinstance(value, (set, tuple)):
        return list(value)
    return str(value)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--roots', required=True, help='JSON mapping role to gallery root')
    ap.add_argument('--generated', help='JSON mapping role to generated image paths')
    ap.add_argument('--pose-refs', help='Directory of pose reference images')
    ap.add_argument('--model', required=True)
    ap.add_argument('--device', default='cpu')
    ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--sample', type=int, default=90)
    ap.add_argument('--keep', type=int, default=40)
    ap.add_argument('--keep-profile', type=int, default=24)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    import tempfile
    import numpy as np
    import torch
    from PIL import Image
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(a.threads)
    model = SentenceTransformer(a.model, device=a.device, local_files_only=True,
                                model_kwargs={'torch_dtype': torch.float32},
                                config_kwargs={'audio_config': None})

    tempdir = tempfile.TemporaryDirectory()
    small = {}

    def small_copy(path):
        if path in small:
            return small[path]
        target = Path(tempdir.name)/f'{len(small):05d}.jpg'
        with Image.open(path) as image:
            image = image.convert('RGB')
            image.thumbnail((640, 640))
            image.save(target, quality=88)
        small[path] = str(target)
        return small[path]

    def embed_images(paths, batch=12):
        prepared = [small_copy(p) for p in paths]
        return model.encode([{'text': '<|image|>', 'image': [p]} for p in prepared], batch_size=batch,
                            normalize_embeddings=True, show_progress_bar=False)

    def embed_texts(values):
        return model.encode(values, batch_size=8, normalize_embeddings=True, show_progress_bar=False)

    texts = {dim: opts for dim, opts in ARCHETYPES.items()}
    texts['framing'] = list(FRAMING_TEXT.values())
    text_vectors = {dim: embed_texts(opts) for dim, opts in texts.items()}
    framing_vectors = {name: text_vectors['framing'][i] for i, name in enumerate(FRAMING_TEXT)}
    archetype_vectors = {dim: text_vectors[dim] for dim in ARCHETYPES}

    roots = json.loads(Path(a.roots).read_text(encoding='utf-8'))
    result = {'schema': 1, 'model': Path(a.model).name, 'roles': {}, 'framing': FRAMING_TEXT,
              'framing_use': {k: list(v) for k, v in FRAMING_USE.items()},
              'dimension_labels': DIMENSION_LABELS}
    for role, root in roots.items():
        candidates = collect(root, a.sample * 3)
        random.Random(17).shuffle(candidates)
        candidates = candidates[:a.sample]
        vectors = embed_images(candidates)
        rows = []
        for path, vec in zip(candidates, vectors):
            framing = {name: float(np.dot(vec, ref)) for name, ref in framing_vectors.items()}
            body = {dim: profile_for_image(vec, {dim: text_vectors[dim]})[dim] for dim in ARCHETYPES}
            is_full = framing['full'] >= max(framing['half'], framing['close'])
            rows.append(dict(path=path, framing={k: round(v, 4) for k, v in framing.items()},
                             full_body=is_full, profile=body))
        gated = [r for r in rows if r['full_body']]
        # Rank by full-body framing evidence and keep a bounded set; galleries are
        # mostly half-body shots, so the gate alone can return too few samples.
        full_rows = sorted(rows, key=lambda r: -r['framing']['full'])[:a.keep_profile]
        selected_paths = {r['path'] for r in full_rows}
        result['roles'][role] = dict(sampled=len(rows), full_body=sum(1 for r in rows if r['full_body']),
                                     profile_samples=len(full_rows),
                                     profile=aggregate(full_rows),
                                     raw=[dict(path=r['path'], scoring=r['framing'], profile=r['profile'])
                                          for r in full_rows],
                                     candidates=sorted(
                                         [dict(path=r['path'], full_score=r['framing']['full'],
                                               top={dim: r['profile'][dim]['text'] for dim in ARCHETYPES})
                                          for r in rows], key=lambda r: -r['full_score'])[:a.keep],
                                     prompt_fragments={framing: describe(aggregate(full_rows), framing)
                                                       for framing in FRAMING_USE})
        print(role, 'sampled', len(rows), 'full', len(full_rows),
              {dim: result['roles'][role]['profile'][dim]['top_text'] for dim in ('head_body', 'silhouette')}, flush=True)

    if a.generated:
        generated = json.loads(Path(a.generated).read_text(encoding='utf-8'))
        result['generated'] = {}
        for role, paths in generated.items():
            paths = [p for p in paths if Path(p).is_file()]
            vectors = embed_images(paths) if paths else []
            rows = []
            for path, vec in zip(paths, vectors):
                body = {dim: profile_for_image(vec, {dim: text_vectors[dim]})[dim] for dim in ARCHETYPES}
                rows.append(dict(path=path, profile=body))
            result['generated'][role] = dict(images=[dict(path=r['path'], profile=r['profile'],
                                                          top={dim: r['profile'][dim]['text'] for dim in ARCHETYPES})
                                                     for r in rows],
                                             profile=aggregate(rows) if rows else {})
            print('generated', role, len(rows), flush=True)

    if a.pose_refs and Path(a.pose_refs).is_dir():
        paths = sorted(p for p in Path(a.pose_refs).iterdir()
                       if p.suffix.lower() in {'.png', '.webp', '.jpg', '.jpeg'})
        vectors = embed_images([str(p) for p in paths]) if paths else []
        rows = [dict(path=str(p), profile={dim: profile_for_image(vec, {dim: text_vectors[dim]})[dim]
                                          for dim in ARCHETYPES})
                for p, vec in zip(paths, vectors)]
        result['pose_refs'] = dict(images=[dict(path=r['path'], profile=r['profile'],
                                                top={dim: r['profile'][dim]['text']
                                                     for dim in ARCHETYPES}) for r in rows],
                                   profile=aggregate(rows) if rows else {})
        print('pose refs', len(rows), flush=True)

    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2, default=_json_default),
                           encoding='utf-8')


if __name__ == '__main__':
    main()
