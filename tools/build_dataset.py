"""Assemble a training dataset from reviewed generated samples and album exports."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
from tools.caption import structured as structured_caption

SCHEMA = 1
SPLITS = ('train', 'val')


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def dhash(path, size=8):
    """64-bit difference hash; returns None when Pillow is unavailable."""
    if Image is None:
        return None
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert('L').resize((size + 1, size), Image.Resampling.LANCZOS)
        pixels = image.tobytes()
    bits = 0
    for row in range(size):
        for column in range(size):
            left = pixels[row * (size + 1) + column]
            right = pixels[row * (size + 1) + column + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(first, second):
    return (first ^ second).bit_count()


def image_size(path):
    if Image is None:
        return None, None
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        return image.width, image.height


def caption_for(item, mode):
    if mode == 'none':
        return ''
    if mode == 'structured':
        return structured_caption(item)
    if mode == 'prompt':
        text = item.get('prompt') or item.get('title') or ''
    else:
        text = item.get('title') or ''
    return ' '.join(str(text).split())[:400]


def sanitize(text, limit=120):
    text = re.sub(r'[\\/:*?"<>|]+', '-', str(text)).strip(' -')
    return text[:limit] or 'sample'


def load_project(project):
    root = Path(project).resolve()
    data = json.loads((root / 'project.json').read_text(encoding='utf-8'))
    auto_path, db_path = root / 'auto.json', root / 'reviews.sqlite3'
    auto = json.loads(auto_path.read_text(encoding='utf-8')) if auto_path.is_file() else {}
    ratings = {}
    changes = []
    if db_path.is_file():
        with sqlite3.connect(db_path) as conn:
            columns = {row[1] for row in conn.execute('PRAGMA table_info(ratings)')}
            reviewer = ',reviewer' if 'reviewer' in columns else ''
            for row in conn.execute('SELECT item,dimension,score,note,state' + reviewer + ' FROM ratings'):
                ratings.setdefault(row[0], {})[row[1]] = dict(
                    score=row[2], note=row[3], state=row[4],
                    reviewer=row[5] if reviewer else '')
            columns = {row[1] for row in conn.execute('PRAGMA table_info(changes)')}
            recheck = ',recheck' if 'recheck' in columns else ''
            for row in conn.execute('SELECT item,dimension,score,previous_score,state,previous_state'
                                    + recheck + ' FROM changes ORDER BY id'):
                changes.append(dict(item=row[0], dimension=row[1], score=row[2], previous_score=row[3],
                                    state=row[4], previous_state=row[5],
                                    recheck=bool(row[6]) if recheck else False))
    return root, data, auto, ratings, changes


def unstable_likeness(changes):
    """Items whose blind re-check flipped the attention decision."""
    flipped = set()
    for row in changes:
        if not row.get('recheck') or row.get('dimension') != 'likeness':
            continue
        if row.get('state') == 'rated' and row.get('previous_state') == 'rated' \
                and row.get('score') != row.get('previous_score'):
            flipped.add(row['item'])
    return flipped


def generated(project, settings, skipped):
    root, project_data, auto, ratings, changes = load_project(project)
    caption_mode = settings.get('caption', 'title')
    require_likeness = settings.get('require_likeness', True)
    require_stable = settings.get('require_stable', False)
    require_human = settings.get('require_human', [])
    exclude_aesthetic_dislike = settings.get('exclude_aesthetic_dislike', True)
    unstable = unstable_likeness(changes) if require_stable else set()
    min_scores = settings.get('min_scores', {})
    samples = []
    for item in project_data['items']:
        item_id = item['id']
        decisions = ratings.get(item_id, {})
        likeness = decisions.get('likeness')
        if require_likeness:
            if not likeness or likeness['state'] != 'rated':
                skipped.append(dict(kind='generated', id=item_id, reason='likeness_pending'))
                continue
            if likeness['score'] != 1:
                skipped.append(dict(kind='generated', id=item_id, reason='likeness_no'))
                continue
        if item_id in unstable:
            skipped.append(dict(kind='generated', id=item_id, reason='unstable_likeness'))
            continue
        aesthetic = decisions.get('aesthetic')
        if (exclude_aesthetic_dislike and aesthetic and aesthetic.get('state') == 'rated'
                and aesthetic.get('score') == 0):
            skipped.append(dict(kind='generated', id=item_id, reason='aesthetic_dislike'))
            continue
        applicability = item.get('applicability') or {}
        inapplicable = [dimension for dimension, value in decisions.items()
                        if dimension != 'likeness' and applicability.get(dimension) is False
                        and value.get('state') == 'rated']
        if inapplicable:
            skipped.append(dict(kind='generated', id=item_id,
                                reason='inapplicable_score:' + inapplicable[0]))
            continue
        for dimension in require_human:
            row = decisions.get(dimension)
            if not row or row.get('state') != 'rated':
                skipped.append(dict(kind='generated', id=item_id, reason=f'missing_score:{dimension}'))
                break
            if row.get('reviewer') == '系统':
                skipped.append(dict(kind='generated', id=item_id, reason=f'system_default:{dimension}'))
                break
        else:
            for dimension, minimum in min_scores.items():
                row = decisions.get(dimension)
                if not row or row.get('state') != 'rated':
                    skipped.append(dict(kind='generated', id=item_id, reason=f'missing_score:{dimension}'))
                    break
                if row['score'] < minimum:
                    skipped.append(dict(kind='generated', id=item_id, reason=f'low_score:{dimension}'))
                    break
            else:
                source = root / item['image']
                if not source.is_file():
                    skipped.append(dict(kind='generated', id=item_id, reason='missing_file'))
                    continue
                samples.append(dict(
                    id=f'gen:{item_id}', source='generated', role=item.get('role', ''), group=f'generated|{item.get("role", "")}|{item.get("batch", "")}',
                    origin=str(source), caption=caption_for(item, caption_mode),
                    provenance={key: item[key] for key in
                                ('seed', 'image_sha256', 'workflow_sha256', 'models', 'framing', 'applicability',
                                 'batch', 'title', 'prompt', 'references') if item.get(key) not in (None, '', [])},
                    gate=dict(likeness=likeness['score'] if likeness else None,
                              reviewer=(likeness or {}).get('reviewer') or '',
                              scores={key: decisions[key]['score'] for key in min_scores if key in decisions})))
    return samples


def real_samples(settings, skipped):
    include_crop = settings.get('include_crop', True)
    include_original = settings.get('include_original', False)
    role_setting = settings.get('role', 'from_album')
    template = settings.get('caption_template', '{album}')
    samples = []
    for manifest_path in settings.get('manifests', []):
        path = Path(manifest_path).expanduser().resolve()
        directory = path.parent
        if not path.is_file():
            skipped.append(dict(kind='real', id=str(path), reason='missing_manifest'))
            continue
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            album = record.get('album', '')
            role = album.split('/')[0] if role_setting == 'from_album' else str(role_setting)
            for kind, enabled, key in (('crop', include_crop, 'output_crop'),
                                       ('original', include_original, 'output_original')):
                if not enabled or not record.get(key):
                    continue
                source = directory / record[key]
                if not source.is_file():
                    skipped.append(dict(kind='real', id=record.get('source', key), reason='missing_file'))
                    continue
                caption = template.format(album=album, note=record.get('note', ''), kind=kind, role=role)
                samples.append(dict(
                    id=f'real:{sanitize(album, 60)}:{record.get("source", "")}:{kind}',
                    source='real', role=role, group=f'real|{album}', origin=str(source),
                    caption=' '.join(caption.split())[:400],
                    provenance={key: value for key, value in record.items()
                                if key not in ('output_crop', 'output_original', 'output_crop_sha256', 'output_original_sha256')},
                    gate=dict(kind=kind, source_sha256=record.get('source_sha256'))))
    return samples


def measure(samples, skipped):
    """Record content hash and dimensions for every candidate; drop unreadable files."""
    measured = []
    for sample in samples:
        try:
            sample['sha256'] = digest(sample['origin'])
            width, height = image_size(sample['origin'])
            sample['width'], sample['height'] = width, height
            sample['bytes'] = Path(sample['origin']).stat().st_size
            sample['dhash'] = dhash(sample['origin'])
        except (OSError, ValueError):
            skipped.append(dict(kind=sample['source'], id=sample['id'], reason='unreadable'))
            continue
        measured.append(sample)
    return measured


def dedupe(samples, threshold, skipped):
    """Drop exact duplicates and near-duplicates, recording why."""
    kept = []
    seen = {}
    for sample in samples:
        if sample['sha256'] in seen:
            skipped.append(dict(kind=sample['source'], id=sample['id'], reason='exact_duplicate',
                                duplicate_of=seen[sample['sha256']]))
            continue
        if sample['dhash'] is not None and threshold > 0:
            for other in kept:
                if other['dhash'] is not None and hamming(sample['dhash'], other['dhash']) <= threshold:
                    skipped.append(dict(kind=sample['source'], id=sample['id'], reason='near_duplicate',
                                        duplicate_of=other['id']))
                    break
            else:
                seen[sample['sha256']] = sample['id']
                kept.append(sample)
                continue
            continue
        seen[sample['sha256']] = sample['id']
        kept.append(sample)
    return kept


def assign_splits(samples, fraction, seed):
    groups = {}
    for sample in samples:
        groups.setdefault(sample['group'], []).append(sample)
    order = sorted(groups, key=lambda group: sha256(f'{seed}|{group}'.encode()).hexdigest())
    for group in order:
        for sample in groups[group]:
            sample['split'] = 'train'
    if fraction <= 0 or len(order) < 2:
        return dict(val_groups=[], note='单个分组，验证集为空' if fraction > 0 else '')
    total = len(samples)
    target = max(1, total * fraction)
    cumulative, best = 0, None
    for index, group in enumerate(order[:-1], 1):
        cumulative += len(groups[group])
        score = abs(cumulative - target)
        if best is None or (score, index) < (best[0], best[1]):
            best = (score, index, cumulative)
    picked = order[:best[1]]
    for group in picked:
        for sample in groups[group]:
            sample['split'] = 'val'
    return dict(val_groups=picked, val_samples=best[2], target=round(target, 2))


def write_dataset(out, samples, summary, force):
    out = Path(out).expanduser().resolve()
    if out.exists() and not force:
        raise ValueError(f'输出目录已存在：{out}（确认后用 --force 覆盖）')
    stage = out.with_name(out.name + '.partial')
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    (stage / 'images').mkdir()
    (stage / 'lists').mkdir()
    manifest = []
    for index, sample in enumerate(samples, 1):
        suffix = Path(sample['origin']).suffix.lower() or '.png'
        name = f'{index:05d}_{sample["split"]}_{sanitize(sample["id"], 60)}{suffix}'
        destination = stage / 'images' / name
        shutil.copy2(sample['origin'], destination)
        copied = digest(destination)
        if copied != sample['sha256']:
            raise ValueError(f'复制后校验失败：{sample["origin"]}')
        record = {key: sample[key] for key in
                  ('id', 'split', 'source', 'role', 'group', 'caption', 'origin', 'sha256', 'bytes',
                   'width', 'height', 'provenance', 'gate') if key in sample}
        record['path'] = f'images/{name}'
        manifest.append(record)
        if sample['caption']:
            (stage / 'images' / f'{Path(name).stem}.txt').write_text(sample['caption'] + '\n', encoding='utf-8')
    (stage / 'manifest.jsonl').write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in manifest),
                                          encoding='utf-8')
    for split in SPLITS:
        rows = [row for row in manifest if row['split'] == split]
        (stage / 'lists' / f'{split}.txt').write_text(''.join(row['path'] + '\n' for row in rows), encoding='utf-8')
    summary['counts'] = {split: sum(1 for row in manifest if row['split'] == split) for split in SPLITS}
    (stage / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    if out.exists():
        shutil.rmtree(out)
    stage.rename(out)
    return out, manifest


def build(spec, force=False):
    out = spec['out']
    project = spec.get('project')
    generated_settings = spec.get('generated', {})
    real_settings = spec.get('real', {})
    if not project and not real_settings.get('manifests'):
        raise ValueError('至少需要 project 或 real.manifests')
    skipped = []
    candidates = []
    if project and generated_settings.get('include', True):
        candidates += generated(project, generated_settings, skipped)
    if real_settings.get('manifests'):
        candidates += real_samples(real_settings, skipped)
    candidates = measure(candidates, skipped)
    dedupe_settings = spec.get('dedupe', {})
    threshold = int(dedupe_settings.get('near_duplicate_hamming', 6))
    samples = dedupe(candidates, threshold, skipped) if dedupe_settings.get('enabled', True) else candidates
    if not samples:
        raise ValueError('过滤后没有可纳入的样本：' + json.dumps(skipped[:5], ensure_ascii=False))
    split_settings = spec.get('split', {})
    split = assign_splits(samples, float(split_settings.get('val_fraction', 0.1)),
                          str(split_settings.get('seed', 'v3')))
    samples.sort(key=lambda sample: (sample['split'] != 'train', sample['id']))
    reasons = {}
    for row in skipped:
        reasons[row['reason']] = reasons.get(row['reason'], 0) + 1
    inputs = {}
    if project:
        root = Path(project).resolve()
        for name in ('project.json', 'auto.json', 'reviews.sqlite3'):
            path = root / name
            if path.is_file():
                inputs[name] = digest(path)
    for manifest in real_settings.get('manifests', []):
        path = Path(manifest).expanduser().resolve()
        if path.is_file():
            inputs[str(path)] = digest(path)
    warnings = []
    if Image is None:
        warnings.append('未安装 Pillow：不记录尺寸，近重复检测关闭（精确哈希仍生效）')
    summary = dict(schema=SCHEMA, created=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   warnings=warnings,
                   spec=spec, inputs=inputs, skipped_count=len(skipped), skipped_reasons=reasons,
                   split=dict(val_fraction=split_settings.get('val_fraction', 0.1),
                              val_groups=split['val_groups'], note=split.get('note', '')),
                   by_source={source: sum(1 for sample in samples if sample['source'] == source)
                              for source in ('generated', 'real')})
    out_path, manifest = write_dataset(out, samples, summary, force)
    (out_path / 'skipped.jsonl').write_text(
        ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in skipped), encoding='utf-8')
    return dict(out=str(out_path), counts=summary['counts'], skipped=reasons, samples=len(manifest),
                val_groups=split['val_groups'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', type=Path, required=True, help='Dataset spec JSON')
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text(encoding='utf-8'))
    result = build(spec, args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
