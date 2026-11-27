"""Turn a fuzzy role body profile into framing-aware prompt fragments."""
import argparse
import json
from pathlib import Path

# Which body attributes can actually be seen at each framing. Anything hidden is
# omitted rather than guessed, so close-ups never receive leg or hip claims.
FRAMING_USE = {
    'close': (),                      # face and neck only
    'upper': ('frame',),              # shoulders and upper chest
    'medium': ('frame', 'silhouette', 'curvature'),   # waist and upper hips
    'full': ('head_body', 'frame', 'silhouette', 'curvature', 'leg_torso'),
}
LABELS = {'head_body': '头身比', 'silhouette': '肩髋轮廓', 'curvature': '三围曲线',
          'leg_torso': '腿身比', 'frame': '骨架'}
HEADER = '身体特征：'


def fragment(profile, framing):
    """Return a declarative fragment for the visible attributes, or '' for close-ups."""
    if framing not in FRAMING_USE:
        raise ValueError(f'unknown framing {framing!r}')
    parts = []
    for dimension in FRAMING_USE[framing]:
        top = profile.get(dimension, {}).get('top_text')
        if not top:
            continue
        confidence = profile[dimension].get('top_share', 0)
        strength = '明显' if confidence >= 0.5 else '略微' if confidence >= 0.3 else ''
        parts.append(f'{LABELS[dimension]}{strength}接近「{top}」')
    if not parts:
        return ''
    return HEADER + '，'.join(parts) + '。'


def inject(prompt, profile, framing, override=None):
    """Insert the framing-appropriate body fragment, replacing any earlier body clause."""
    text = override if override is not None else fragment(profile, framing)
    if not text:
        return prompt
    cleaned = prompt
    marker = '身体特征：'
    if marker in cleaned:
        head, rest = cleaned.split(marker, 1)
        tail = rest.split('。', 1)[1] if '。' in rest else ''
        cleaned = head.rstrip('；。') + '。' + tail
    clause = '；' + text.rstrip('。')
    if '。面部清晰' in cleaned:
        return cleaned.replace('。面部清晰', clause + '。面部清晰', 1)
    return cleaned.rstrip('。') + clause + '。'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--profiles', required=True, type=Path)
    ap.add_argument('--role', required=True)
    ap.add_argument('--framing', required=True, choices=sorted(FRAMING_USE))
    ap.add_argument('--prompt')
    ap.add_argument('--out', type=Path)
    a = ap.parse_args()
    data = json.loads(a.profiles.read_text(encoding='utf-8'))
    profile = data['roles'][a.role]['profile']
    text = fragment(profile, a.framing)
    result = inject(a.prompt, profile, a.framing) if a.prompt else text
    if a.out:
        a.out.write_text(result, encoding='utf-8')
    print(result)


if __name__ == '__main__':
    main()
