"""Create a local review project from ComfyUI SaveImage outputs and their PNG metadata."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PIL import Image

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.infer_framing import APPLICABILITY, classify


def linked_nodes(graph, key):
    seen, pending = set(), [key]
    while pending:
        current = pending.pop()
        if current in seen or current not in graph:
            continue
        seen.add(current)
        values = graph[current].get('inputs', {}).values()
        pending.extend(v[0] for v in values if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str))
    return [node for key, node in graph.items() if key in seen]


MODEL_KEYS = {'ckpt_name', 'unet_name', 'lora_name', 'clip_name', 'vae_name'}


def describe(file, output_root, input_root):
    image_bytes = file.read_bytes()
    with Image.open(BytesIO(image_bytes)) as img:
        raw_prompt = img.info.get('prompt') or ''
        graph = json.loads(raw_prompt or '{}')
    names = [key for key, node in graph.items() if node.get('class_type') == 'SaveImage'
             and file.stem.startswith(Path(str(node.get('inputs', {}).get('filename_prefix', ''))).name + '_')]
    if len(names) > 1:
        names = []
    nodes = linked_nodes(graph, names[0]) if names else list(graph.values())
    prompts, refs = [], []
    seeds = {n['inputs']['seed'] for n in nodes if n.get('class_type') == 'KSampler'
             and isinstance(n.get('inputs', {}).get('seed'), int)}
    for n in nodes:
        values = n.get('inputs', {})
        prompt = values.get('prompt')
        if isinstance(prompt, str) and prompt not in prompts:
            prompts.append(prompt)
        if input_root and n.get('class_type') == 'LoadImage' and isinstance(values.get('image'), str):
            ref = (input_root / values['image']).resolve()
            if ref.is_relative_to(input_root) and ref.is_file() and ref.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp', '.avif'}:
                if not any(r['image'] == str(ref) for r in refs):
                    refs.append(dict(image=str(ref), label=f'输入参考 {len(refs)+1}'))
    result = dict(title=file.stem, image=str(file), prompt=prompts[0] if len(prompts) == 1 else '', references=refs,
                  image_sha256=sha256(image_bytes).hexdigest())
    framing = classify(result['prompt']) if result['prompt'] else None
    if framing:
        result['framing'] = framing
        result['applicability'] = APPLICABILITY[framing].copy()
    if raw_prompt:
        result['workflow_sha256'] = sha256(raw_prompt.encode('utf-8')).hexdigest()
    models = sorted({value for node in (graph.values() if graph else [])
                     for key, value in node.get('inputs', {}).items()
                     if key in MODEL_KEYS and isinstance(value, str)})
    if models:
        result['models'] = models
    if len(seeds) == 1:
        result['seed'] = seeds.pop()
    if len(prompts) > 1:
        result['import_note'] = 'Multiple prompts in PNG graph. Add the intended branch prompt to project.json.'
    return result, file.relative_to(output_root).as_posix()


def reimport_warning(existing, record, root):
    expected = existing.get('image_sha256')
    if expected in (None, ''):
        return 'No recorded image_sha256 to verify the previously reviewed image.'
    if not isinstance(expected, str) or expected.lower() != record['image_sha256']:
        return ('PNG does not match the recorded image_sha256. Restore the reviewed PNG '
                'or import the replacement under a different relative path.')
    stored = root / existing['image']
    if stored == Path(record['image']):
        return None
    # A different output root can contain the same relative name. The desk still serves the original path.
    match = f'A matching PNG is at {record["image"]}.'
    try:
        if not stored.is_file():
            return f'The recorded image is missing at {stored}. {match}'
        actual = sha256(stored.read_bytes()).hexdigest()
    except OSError as exc:
        return f'Cannot read the recorded image at {stored} ({exc.strerror}). {match}'
    if actual != record['image_sha256']:
        return f'The image at {stored} differs from its recorded image_sha256. {match}'
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--outputs', type=Path, required=True)
    p.add_argument('--inputs', type=Path)
    p.add_argument('--project', type=Path, required=True)
    p.add_argument('--batch', required=True)
    p.add_argument('--role', required=True)
    args = p.parse_args()
    outputs = args.outputs.resolve(strict=True)
    inputs = args.inputs.resolve(strict=True) if args.inputs else None
    root = args.project.resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / 'project.json'
    project = json.loads(manifest.read_text()) if manifest.is_file() else dict(items=[], asset_roots=[])
    roots = {str((root / x).resolve()) for x in project.get('asset_roots', [])}
    roots.update([str(outputs), *([str(inputs)] if inputs else [])])
    project['asset_roots'] = sorted(roots)
    items = {i['id']: i for i in project['items']}
    added, skipped = 0, 0
    for file in sorted(outputs.rglob('*.png')):
        resolved = file.resolve()
        if not resolved.is_relative_to(outputs):
            continue
        try:
            record, name = describe(resolved, outputs, inputs)
        except (OSError, ValueError) as exc:
            print(f'Skip {file.name}: {exc}')
            skipped += 1
            continue
        key = sha256('\n'.join([args.batch, args.role, name]).encode()).hexdigest()[:24]
        if key not in items:
            items[key] = dict(record, id=key, batch=args.batch, role=args.role)
            added += 1
            continue
        warning = reimport_warning(items[key], record, root)
        if warning:
            print(f'Skip {name} (item {key}). {warning}', file=sys.stderr)
            skipped += 1
    project['items'] = list(items.values())
    with TemporaryDirectory(prefix='.import-', dir=root) as staging:
        temp = Path(staging) / manifest.name
        temp.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(manifest)
    print(f'Imported {added} new items, skipped {skipped}; {len(items)} total')


if __name__ == '__main__':
    main()
