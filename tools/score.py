"""Run local EmbeddingGemma 2 with contrastive image/text checks or explicit paired crops."""
import argparse
import json
from pathlib import Path
import tempfile


def grade(margin):
    # Heuristic ordinal bins, not a calibrated likelihood.
    return sum(margin >= threshold for threshold in (-.06, -.025, .015, .05, .09))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--model', required=True, help='Local multimodal EmbeddingGemma 2 checkpoint')
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--vectors', type=Path, help='Optional local file containing full-image embeddings for preference comparison')
    parser.add_argument('--vectors-only', action='store_true', help='Export embeddings without recomputing automatic ratings')
    args = parser.parse_args()
    if args.vectors_only and not args.vectors:
        parser.error('--vectors-only requires --vectors')
    import numpy as np
    from PIL import Image
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(args.threads)
    model = SentenceTransformer(args.model, device=args.device, local_files_only=True,
                                model_kwargs={'torch_dtype': torch.float32 if args.device == 'cpu' else torch.bfloat16},
                                config_kwargs={'audio_config': None})
    root = args.project.resolve()
    project = json.loads((root / 'project.json').read_text())
    allowed = [root, *((root / p).resolve() for p in project.get('asset_roots', []))]
    output = root / 'auto.json'
    results = json.loads(output.read_text()) if output.is_file() else {}
    cache = {}

    def encode(values):
        return model.encode(values, batch_size=8, normalize_embeddings=True, show_progress_bar=False)

    with tempfile.TemporaryDirectory() as temp:
        def vector(image, crop=None):
            path = (root / image).resolve()
            if not any(path.is_relative_to(base) for base in allowed):
                raise ValueError(f'Image path is outside configured roots: {image}')
            key = (path, tuple(crop or []))
            if key not in cache:
                if crop:
                    with Image.open(path) as full:
                        w, h = full.size
                        a, b, c, d = crop
                        if not (0 <= a < c <= 1 and 0 <= b < d <= 1):
                            raise ValueError(f'Invalid normalized crop: {crop}')
                        path = Path(temp) / 'crop.png'
                        full.crop((int(a*w), int(b*h), int(c*w), int(d*h))).convert('RGB').save(path)
                cache[key] = encode([{'text': '<|image|>', 'image': [str(path)]}])[0]
            return cache[key]

        vectors = {}
        for item in project['items'][:args.limit]:
            if args.vectors:
                vectors[item['id']] = [round(float(v), 7) for v in vector(item['image'])]
            if args.vectors_only:
                continue
            checks = item.get('checks', {})
            if not checks:
                continue
            row = {}
            for dimension, spec in checks.items():
                if item.get('applicability', {}).get(dimension) is False:
                    continue
                expected, alternative = spec.get('target'), spec.get('alternative')
                if expected and alternative:
                    similarities = encode([expected, alternative]) @ vector(item['image'], spec.get('output_crop'))
                    margin = float(similarities[0] - similarities[1])
                    row[dimension] = dict(score=grade(margin), method='EmbeddingGemma 2 · image/text contrast',
                                          target=expected, alternative=alternative, raw=[round(float(x), 5) for x in similarities],
                                          margin=round(margin, 5), provisional=True)
                if spec.get('paired_crops'):
                    pair = spec['paired_crops']
                    img = vector(item['image'], pair['output_crop'])
                    same, control = (vector(p['image'], p['crop']) for p in (pair['reference'], pair['control']))
                    values = [float(np.dot(img, x)) for x in (same, control)]
                    margin = values[0] - values[1]
                    row[dimension] = dict(score=grade(margin), method='EmbeddingGemma 2 · regional comparison',
                                          target='指定区域与同角色参照的相似性', alternative='同区域对照图的相似性',
                                          raw=[round(x, 5) for x in values], margin=round(margin, 5), provisional=True)
            if row:
                results[item['id']] = {**results.get(item['id'], {}), **row}
                partial = output.with_suffix('.tmp')
                partial.write_text(json.dumps(results, ensure_ascii=False, indent=2))
                partial.replace(output)
                print(item['id'], len(row), flush=True)
        if args.vectors:
            manifest = dict(schema=1, model=Path(args.model).name, feature='normalized_full_image', vectors=vectors)
            args.vectors.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
