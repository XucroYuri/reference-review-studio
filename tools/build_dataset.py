"""Assemble a training dataset from reviewed generated samples and album exports."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory, mkdtemp

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
from tools.calibrate import rating_source
from tools.caption import structured as structured_caption
from tools.review_history import annotate_legacy_undo
from tools.verify_dataset import verify

SCHEMA = 1
SPLITS = ('train', 'val')
SHA256_PATTERN = re.compile(r'[0-9a-fA-F]{64}')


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


def load_project(project, *, include_evidence=False):
    root = Path(project).resolve()
    data = json.loads((root / 'project.json').read_text(encoding='utf-8'))
    auto_path, db_path = root / 'auto.json', root / 'reviews.sqlite3'
    auto = json.loads(auto_path.read_text(encoding='utf-8')) if auto_path.is_file() else {}
    ratings, changes = {}, []
    if db_path.is_file():
        with closing(sqlite3.connect(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            if conn.execute('PRAGMA table_info(ratings)').fetchone():
                for record in conn.execute('SELECT * FROM ratings'):
                    row = dict(record)
                    row.setdefault('reviewer', '')
                    ratings.setdefault(row.pop('item'), {})[row.pop('dimension')] = row
            columns = {row[1] for row in conn.execute('PRAGMA table_info(changes)')}
            if columns:
                fields = ['id', 'item', 'dimension', 'score', 'note', 'state', 'previous_score', 'previous_note',
                          'previous_state', 'reviewer', 'updated', 'recheck', 'undone_by', 'undo_of',
                          'action_id', 'previous_row', 'legacy_ambiguous']
                if include_evidence:
                    fields.extend(('automatic', 'source'))
                select = ','.join(field for field in fields if field in columns)
                for record in conn.execute(f'SELECT {select} FROM changes ORDER BY id'):
                    row = dict(record)
                    row['recheck'] = bool(row.get('recheck'))
                    if include_evidence and isinstance(row.get('automatic'), str):
                        try:
                            row['automatic'] = json.loads(row['automatic'])
                        except ValueError:
                            row['automatic'] = None
                    changes.append(row)
    annotate_legacy_undo(changes, ratings)
    return root, data, auto, ratings, changes


def unstable_likeness(changes):
    """Items with an active blind recheck that flipped a rated likeness decision."""
    return {row['item'] for row in changes if row.get('recheck') and row.get('dimension') == 'likeness'
            and not row.get('undone_by') and not row.get('undo_of')
            and row.get('state') == 'rated' and row.get('previous_state') == 'rated'
            and row.get('score') != row.get('previous_score')}


def review_exclusion(item, decisions, settings, unstable=()):
    """The builder and advisory report apply the same review-label exclusions."""
    likeness = decisions.get('likeness') or {}
    if settings.get('require_likeness', True):
        if likeness.get('state') != 'rated' or likeness.get('score') is None:
            return 'likeness_pending'
        if likeness['score'] != 1:
            return 'likeness_no'
    if item['id'] in unstable:
        return 'unstable_likeness'
    aesthetic = decisions.get('aesthetic') or {}
    if settings.get('exclude_aesthetic_dislike', True) and aesthetic.get('state') == 'rated' and aesthetic.get('score') == 0:
        return 'aesthetic_dislike'
    applicability = item.get('applicability') or {}
    for dimension, row in decisions.items():
        if dimension != 'likeness' and applicability.get(dimension) is False and row.get('state') == 'rated':
            return f'inapplicable_score:{dimension}'
    for dimension in settings.get('require_human', []):
        row = decisions.get(dimension) or {}
        if row.get('state') != 'rated' or type(row.get('score')) is not int:
            return f'missing_score:{dimension}'
        if rating_source(row) == 'system':
            return f'system_default:{dimension}'
    for dimension, floor in settings.get('min_scores', {}).items():
        row = decisions.get(dimension) or {}
        if row.get('state') != 'rated' or type(row.get('score')) is not int:
            return f'missing_score:{dimension}'
        if row['score'] < floor:
            return f'low_score:{dimension}'
    return None


def generated(project, settings, skipped):
    root, project_data, _, ratings, changes = load_project(project)
    caption_mode = settings.get('caption', 'title')
    unstable = unstable_likeness(changes) if settings.get('require_stable') else set()
    min_scores = settings.get('min_scores', {})
    samples = []
    for item in project_data['items']:
        item_id = item['id']
        decisions = ratings.get(item_id, {})
        reason = review_exclusion(item, decisions, settings, unstable)
        source = root / item['image']
        expected = item.get('image_sha256')
        if not reason and not source.is_file():
            reason = 'missing_file'
        if not reason and expected not in (None, '') and (
                not isinstance(expected, str) or not SHA256_PATTERN.fullmatch(expected)):
            reason = 'invalid_image_sha256'
        if reason:
            skipped.append(dict(kind='generated', id=item_id, reason=reason))
            continue
        likeness = decisions.get('likeness') or {}
        samples.append(dict(
            id=f'gen:{item_id}', source='generated', role=item.get('role', ''), group=f'generated|{item.get("role", "")}|{item.get("batch", "")}',
            origin=str(source), expected_sha256=expected.lower() if expected else None,
            caption=caption_for(item, caption_mode),
            provenance={key: item[key] for key in
                        ('seed', 'image_sha256', 'workflow_sha256', 'models', 'framing', 'applicability',
                         'batch', 'title', 'prompt', 'references') if item.get(key) not in (None, '', [])},
            gate=dict(likeness=likeness.get('score'), reviewer=likeness.get('reviewer') or '',
                      scores={key: decisions[key]['score'] for key in min_scores})))
    return samples


def real_samples(settings, inputs):
    include_crop = settings.get('include_crop', True)
    include_original = settings.get('include_original', False)
    role_setting = settings.get('role', 'from_album')
    template = settings.get('caption_template', '{album}')
    samples = []
    for manifest_path in settings.get('manifests', []):
        path = Path(manifest_path).expanduser().resolve()
        try:
            manifest = path.read_bytes()
            lines = manifest.decode('utf-8').splitlines()
        except (OSError, ValueError) as exc:
            raise ValueError(f'无法读取相册清单：{path}（{exc}）') from exc
        inputs[str(path)] = sha256(manifest).hexdigest()
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError('应为 JSON 对象')
            except ValueError as exc:
                raise ValueError(f'相册清单 {path} 第 {number} 行无效：{exc}') from exc
            album = record.get('album', '')
            role = album.split('/')[0] if role_setting == 'from_album' else str(role_setting)
            for kind, enabled, key in (('crop', include_crop, 'output_crop'),
                                       ('original', include_original, 'output_original')):
                if not enabled:
                    continue
                name, expected = record.get(key), record.get(key + '_sha256')
                if name in (None, '') and expected in (None, ''):
                    continue
                location = f'相册清单 {path} 第 {number} 行 {key}'
                if not isinstance(name, str) or not name:
                    raise ValueError(f'{location} 缺少有效的文件路径')
                source = (path.parent / name).resolve()
                if not source.is_file():
                    raise ValueError(f'{location} 文件不存在：{source}')
                if expected not in (None, '') and (not isinstance(expected, str) or not SHA256_PATTERN.fullmatch(expected)):
                    raise ValueError(f'{location} 的 sha256 无效：{source}')
                caption = template.format(album=album, note=record.get('note', ''), kind=kind, role=role)
                samples.append(dict(
                    id=f'real:{sanitize(album, 60)}:{record.get("source", "")}:{kind}',
                    source='real', role=role, group=f'real|{album}', origin=str(source),
                    expected_sha256=expected.lower() if expected else None,
                    caption=' '.join(caption.split())[:400],
                    provenance={key: value for key, value in record.items()
                                if key not in ('output_crop', 'output_original', 'output_crop_sha256', 'output_original_sha256')},
                    gate=dict(kind=kind, source_sha256=record.get('source_sha256'))))
        if not any(line.strip() for line in lines):
            raise ValueError(f'相册清单没有任何记录：{path}')
    return samples


def measure(samples, skipped):
    """Hash input files and record their visual dimensions before writing output."""
    measured = []
    for sample in samples:
        source = Path(sample['origin'])
        required = sample['source'] == 'real'
        try:
            sample['sha256'] = digest(source)
        except OSError as exc:
            if required:
                raise ValueError(f'无法读取选定的相册文件：{source}（{exc}）') from exc
            skipped.append(dict(kind=sample['source'], id=sample['id'], reason='unreadable'))
            continue
        expected = sample.get('expected_sha256')
        if expected and sample['sha256'] != expected:
            if required:
                raise ValueError(f'相册文件 sha256 不匹配：{source}（清单 {expected[:12]}，实际 {sample["sha256"][:12]}）')
            skipped.append(dict(kind=sample['source'], id=sample['id'], reason='image_sha256_mismatch',
                                expected_sha256=expected, actual_sha256=sample['sha256']))
            continue
        try:
            sample['width'], sample['height'] = image_size(source)
            sample['bytes'] = source.stat().st_size
            sample['dhash'] = dhash(source)
        except (OSError, ValueError) as exc:
            if required and (expected or isinstance(exc, (FileNotFoundError, PermissionError))):
                raise ValueError(f'无法读取选定的相册图片：{source}（{exc}）') from exc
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


def publish_dataset(stage, out, force):
    backup = None
    try:
        if out.is_symlink() or (out.exists() and not out.is_dir()):
            raise ValueError(f'输出路径必须是普通目录：{out}')
        if out.exists():
            if not force:
                raise ValueError(f'输出目录已存在：{out}（确认后用 --force 覆盖）')
            backup = Path(mkdtemp(prefix=f'.{out.name}.previous-', dir=out.parent)) / 'dataset'
            out.rename(backup)
        stage.rename(out)
    except BaseException:
        if backup is not None:
            if backup.is_dir():
                try:
                    backup.rename(out)
                except OSError as exc:
                    raise RuntimeError(f'无法恢复旧数据集，旧目录保存在 {backup}（{exc}）') from exc
            backup.parent.rmdir()
        raise
    if backup is not None:
        shutil.rmtree(backup.parent)


def write_dataset(out, samples, summary, skipped, force):
    if out.is_symlink() or (out.exists() and not out.is_dir()):
        raise ValueError(f'输出路径必须是普通目录：{out}')
    if out.exists() and not force:
        raise ValueError(f'输出目录已存在：{out}（确认后用 --force 覆盖）')
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=f'.{out.name}.partial-', dir=out.parent) as temporary:
        stage = Path(temporary) / 'dataset'
        (stage / 'images').mkdir(parents=True)
        (stage / 'lists').mkdir()
        manifest = []
        for index, sample in enumerate(samples, 1):
            suffix = Path(sample['origin']).suffix.lower() or '.png'
            name = f'{index:05d}_{sample["split"]}_{sanitize(sample["id"], 60)}{suffix}'
            shutil.copy2(sample['origin'], stage / 'images' / name)
            record = {key: sample[key] for key in
                      ('id', 'split', 'source', 'role', 'group', 'caption', 'origin', 'sha256', 'bytes',
                       'width', 'height', 'provenance', 'gate') if key in sample}
            record['path'] = f'images/{name}'
            manifest.append(record)
            if sample['caption']:
                (stage / 'images' / f'{Path(name).stem}.txt').write_text(sample['caption'] + '\n', encoding='utf-8')
        for filename, rows in (('manifest.jsonl', manifest), ('skipped.jsonl', skipped)):
            (stage / filename).write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows),
                                          encoding='utf-8')
        for split in SPLITS:
            paths = (row['path'] + '\n' for row in manifest if row['split'] == split)
            (stage / 'lists' / f'{split}.txt').write_text(''.join(paths), encoding='utf-8')
        (stage / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        report = verify(stage, strict=True)
        if report['errors']:
            raise ValueError('数据集校验失败：' + '；'.join(report['errors'][:5]))
        publish_dataset(stage, out, force)


def build(spec, force=False, *, dry_run=False):
    requested = Path(spec['out']).expanduser()
    if requested.is_symlink():
        raise ValueError(f'输出路径必须是普通目录：{requested}')
    out = requested.resolve()
    project = spec.get('project')
    generated_settings = spec.get('generated', {})
    real_settings = spec.get('real', {})
    if not (project and generated_settings.get('include', True)) and not real_settings.get('manifests'):
        raise ValueError('至少需要一个启用的评审项目或 real.manifests')
    skipped = []
    inputs = {}
    candidates = real_samples(real_settings, inputs)
    source_paths = [Path(path) for path in inputs] + [Path(row['origin']) for row in candidates]
    if project:
        root = Path(project).resolve()
        source_paths.append(root)
        # All project assets remain inputs even when this build excludes generated samples.
        manifest = json.loads((root / 'project.json').read_text(encoding='utf-8'))
        for item in manifest['items']:
            values = [item['image'], *(ref['image'] for ref in item.get('references', []))]
            source_paths.extend((root / value).resolve() for value in values)
        if generated_settings.get('include', True):
            generated_candidates = generated(project, generated_settings, skipped)
            candidates = generated_candidates + candidates
    if any(out == path or out in path.parents for path in source_paths):
        raise ValueError(f'输出目录包含数据集输入：{out}')
    candidates = measure(candidates, skipped)
    dedupe_settings = spec.get('dedupe', {})
    threshold = int(dedupe_settings.get('near_duplicate_hamming', 6))
    samples = dedupe(candidates, threshold, skipped) if dedupe_settings.get('enabled', True) else candidates
    if not samples and not dry_run:
        raise ValueError('过滤后没有可纳入的样本：' + json.dumps(skipped[:5], ensure_ascii=False))
    split_settings = spec.get('split', {})
    split = assign_splits(samples, float(split_settings.get('val_fraction', 0.1)),
                          str(split_settings.get('seed', 'v3')))
    samples.sort(key=lambda sample: (sample['split'] != 'train', sample['id']))
    reasons = dict(Counter(row['reason'] for row in skipped))
    counts = {name: sum(row['split'] == name for row in samples) for name in SPLITS}
    by_source = {source: sum(row['source'] == source for row in samples) for source in ('generated', 'real')}
    warnings = []
    if Image is None:
        warnings.append('未安装 Pillow，无法记录尺寸或检测近似重复')
    unverified = sum(row['source'] == 'generated' and row['expected_sha256'] is None for row in samples)
    if unverified:
        warnings.append(f'{unverified} 个入选生成样片未记录 image_sha256，无法核对文件是否为评审时的图片')
    result = dict(out=str(out), counts=counts, skipped=reasons, samples=len(samples),
                  val_groups=split['val_groups'], warnings=warnings)
    if dry_run:
        return dict(result, dry_run=True, by_source=by_source)
    if project:
        for name in ('project.json', 'auto.json', 'reviews.sqlite3'):
            path = root / name
            if path.is_file():
                inputs[name] = digest(path)
    summary = dict(schema=SCHEMA, created=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   warnings=warnings, spec=spec, inputs=inputs, skipped_count=len(skipped), skipped_reasons=reasons,
                   split=dict(val_fraction=split_settings.get('val_fraction', 0.1),
                              val_groups=split['val_groups'], note=split.get('note', '')),
                   by_source=by_source, counts=counts)
    write_dataset(out, samples, summary, skipped, force)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', type=Path, required=True, help='Dataset spec JSON')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--dry-run', action='store_true', help='Preview sample counts and exclusions without writing')
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text(encoding='utf-8'))
        result = build(spec, args.force, dry_run=args.dry_run)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, str(exc) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
