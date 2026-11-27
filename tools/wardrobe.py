"""Compose adult, non-exposed wardrobe clauses that match the chosen framing."""
import argparse
import json
from pathlib import Path

CATALOG = Path(__file__).resolve().parent.parent / 'data/wardrobe_catalog.json'
FRAMING_USE = {'close': ('neckline', 'fabric', 'accessory'), 'upper': ('shoulder', 'sleeve', 'neckline', 'outer'),
               'medium': ('waist', 'cut', 'outer'), 'full': ('full',)}
VISIBILITY = {'close': 'close', 'upper': 'upper', 'medium': 'medium', 'full': 'full'}


def load(path=CATALOG):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def wardrobe_fragment(look, framing, palette=None):
    """Describe only the garment details that the framing can show."""
    if framing not in VISIBILITY:
        raise ValueError(f'unknown framing {framing!r}')
    items = look.get('items', {})
    main = items.get('main') or items.get('outer') or ''
    layers = [items[key] for key in ('outer', 'bottom') if items.get(key)]
    fabric = look.get('fabric', '')
    details = look.get('details', '')
    accessories = look.get('accessories', '')
    shoes = look.get('shoes', '')
    parts = []
    if framing == 'close':
        parts.append(f'上装{main}' if main else '上装')
        if fabric:
            parts.append(fabric)
        if accessories:
            parts.append(accessories)
    elif framing == 'upper':
        parts.append(f'上装{main}')
        if layers:
            parts.append('外搭或下装为' + '、'.join(layers))
        if details:
            parts.append(details)
        if accessories:
            parts.append(accessories)
    elif framing == 'medium':
        parts.append(f'上装{main}')
        if layers:
            parts.append('搭配' + '、'.join(layers))
        if details:
            parts.append(details)
    else:
        full = [main] + layers
        parts.append('整套为' + '、'.join(full))
        if fabric or details:
            parts.append('，'.join(x for x in (fabric, details) if x))
        if accessories:
            parts.append(accessories)
        if shoes:
            parts.append(f'鞋为{shoes}')
    colors = ''
    if palette:
        colors = '主色为' + '、'.join(palette) + '。'
    text = '服饰：' + '；'.join(parts) + '。'
    if framing == 'full':
        text += '人物正常成人着装，服饰整洁合身，不使用暴露或情色化表达。'
    return colors + text


def choose(catalog, look_id=None, used=()):
    """Pick an unused look, preferring a different category from the last one."""
    looks = catalog['looks']
    if look_id:
        match = next((look for look in looks if look['id'] == look_id), None)
        if not match:
            raise ValueError(f'unknown look {look_id!r}')
        return match
    pool = [look for look in looks if look['id'] not in used and look.get('category') != '对照']
    if not pool:
        pool = [look for look in looks if look['id'] not in used] or looks
    used_categories = {look['category'] for look in looks if look['id'] in used}
    fresh = [look for look in pool if look['category'] not in used_categories] or pool
    return fresh[0]


def palette(catalog, look, index=0):
    names = look.get('palettes') or []
    if not names:
        return []
    key = names[index % len(names)]
    return catalog.get('palettes', {}).get(key, [])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--catalog', type=Path, default=CATALOG)
    ap.add_argument('--look')
    ap.add_argument('--framing', required=True, choices=sorted(VISIBILITY))
    ap.add_argument('--palette-index', type=int, default=0)
    a = ap.parse_args()
    catalog = load(a.catalog)
    look = choose(catalog, a.look)
    print(wardrobe_fragment(look, a.framing, palette(catalog, look, a.palette_index)))


if __name__ == '__main__':
    main()
