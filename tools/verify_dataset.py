"""Verify a dataset directory assembled by tools/build_dataset.py."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

try:
    from PIL import Image
except ImportError:
    Image = None

REQUIRED = ('id', 'path', 'sha256', 'split', 'source')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sidecar(path):
    return path.with_suffix('.txt')


def verify(dataset):
    root = Path(dataset).expanduser().resolve()
    errors, warnings = [], []
    if not root.is_dir():
        return dict(dataset=str(root), errors=['目录不存在'], warnings=[], counts={})
    manifest_path = root / 'manifest.jsonl'
    if not manifest_path.is_file():
        return dict(dataset=str(root), errors=['缺少 manifest.jsonl'], warnings=[], counts={})
    rows = []
    for number, line in enumerate(manifest_path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f'manifest.jsonl 第 {number} 行不是 JSON：{exc}')
            continue
        rows.append(row)
    counts = {'manifest': len(rows), 'train': 0, 'val': 0}
    ids, hashes, groups = {}, {}, {}
    for row in rows:
        missing = [key for key in REQUIRED if not row.get(key)]
        if missing:
            errors.append(f'{row.get("id", "?")}: 清单缺少字段 {missing}')
            continue
        if row['id'] in ids:
            errors.append(f'重复 id：{row["id"]}')
        ids[row['id']] = row
        counts[row['split']] = counts.get(row['split'], 0) + 1
        path = root / row['path']
        if not path.is_file():
            errors.append(f'{row["id"]}: 文件不存在 {row["path"]}')
            continue
        actual = digest(path)
        if actual != row['sha256']:
            errors.append(f'{row["id"]}: sha256 不匹配（清单 {row["sha256"][:12]} 实际 {actual[:12]}）')
        if row.get('bytes') is not None and path.stat().st_size != row['bytes']:
            errors.append(f'{row["id"]}: 字节数不匹配')
        if row['sha256'] in hashes:
            errors.append(f'{row["id"]}: 与 {hashes[row["sha256"]]} 内容重复')
        hashes[row['sha256']] = row['id']
        if Image is not None and row.get('width') and row.get('height'):
            with Image.open(path) as source:
                if list(source.size) != [row['width'], row['height']]:
                    errors.append(f'{row["id"]}: 尺寸不匹配')
        if row.get('caption'):
            text = sidecar(path)
            if not text.is_file():
                errors.append(f'{row["id"]}: 缺少字幕文件 {text.name}')
            elif text.read_text(encoding='utf-8').strip() != row['caption']:
                warnings.append(f'{row["id"]}: 字幕文件与清单不一致')
        group = row.get('group') or f'{row["source"]}|{row["role"]}'
        if group in groups and groups[group] != row['split']:
            errors.append(f'组 {group} 同时出现在 {groups[group]} 和 {row["split"]}')
        groups[group] = row['split']
        if row['split'] not in ('train', 'val'):
            errors.append(f'{row["id"]}: 未知 split {row["split"]}')
    if counts['val'] == 0:
        warnings.append('验证集为空（只有一个组或 val_fraction 为 0）')
    for split in ('train', 'val'):
        list_path = root / 'lists' / f'{split}.txt'
        expected = [row['path'] for row in rows if row['split'] == split]
        if not list_path.is_file():
            errors.append(f'缺少 lists/{split}.txt')
        else:
            actual = [line for line in list_path.read_text(encoding='utf-8').splitlines() if line]
            if actual != expected:
                errors.append(f'lists/{split}.txt 与清单不一致')
    summary_path = root / 'summary.json'
    if summary_path.is_file():
        summary = json.loads(summary_path.read_text(encoding='utf-8'))
        declared = summary.get('counts')
        if declared and (declared.get('train') != counts['train'] or declared.get('val') != counts['val']):
            errors.append(f'summary counts {declared} 与清单 {counts} 不一致')
        if summary.get('skipped_count') is not None and (root / 'skipped.jsonl').is_file():
            lines = sum(1 for line in (root / 'skipped.jsonl').read_text(encoding='utf-8').splitlines() if line)
            if lines != summary['skipped_count']:
                warnings.append('skipped.jsonl 行数与 summary.skipped_count 不一致')
    else:
        warnings.append('缺少 summary.json')
    return dict(dataset=str(root), errors=errors, warnings=warnings, counts=counts,
                groups=len(groups), sources={source: sum(1 for row in rows if row['source'] == source)
                                             for source in ('generated', 'real') if any(row['source'] == source for row in rows)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--json', type=Path)
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args()
    report = verify(args.dataset)
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if not args.quiet:
        print(f'{report["dataset"]}: {report["counts"]}')
        for warning in report['warnings']:
            print('警告:', warning)
        for error in report['errors']:
            print('错误:', error)
        print('通过' if not report['errors'] else f'{len(report["errors"])} 个错误')
    raise SystemExit(1 if report['errors'] else 0)


if __name__ == '__main__':
    main()
