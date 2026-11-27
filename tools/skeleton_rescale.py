"""Rescale an OpenPose COCO-18 skeleton to a target head-to-body proportion.

Scales vertical distances below the neck while keeping the head joints fixed, so the
rendered guide implies a shorter or longer body relative to the head. Useful when a
model's default full-body proportions drift from the character reference.
"""
import argparse
import json
from pathlib import Path

HEAD = (0, 14, 15, 16, 17)      # nose, eyes, ears
NECK = 1
TORSO = (2, 5, 8, 11)           # shoulders and hips
LIMBS = (3, 4, 6, 7, 9, 10, 12, 13)


def scale(points, factor, anchor=None):
    """Scale y offsets from the anchor for every joint except the head."""
    if min(points[NECK][2], points[TORSO[2]][2], points[TORSO[3]][2]) <= 0:
        raise ValueError('Skeleton needs a visible neck and both hips')
    if anchor is None:
        anchor = (points[0][0], points[0][1]) if points[0][2] > 0 else (points[NECK][0], points[NECK][1])
    base_y = anchor[1]
    out = []
    for index, (x, y, confidence) in enumerate(points):
        if index in HEAD or confidence <= 0:
            out.append((x, y, confidence))
            continue
        out.append((x, base_y + (y - base_y) * factor, confidence))
    return out


def target_factor(head_body_current, head_body_target):
    """Linear estimate of the vertical scale that moves the measured ratio to target."""
    if head_body_current <= 0 or head_body_target <= 0:
        raise ValueError('Ratios must be positive')
    return round(head_body_target / head_body_current, 4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pose', required=True, type=Path)
    parser.add_argument('--factor', required=True, type=float)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--render', action='store_true', help='Also write a rendered PNG next to the JSON')
    args = parser.parse_args()
    if not 0.4 <= args.factor <= 1.6:
        parser.error('factor must stay between 0.4 and 1.6 to avoid degenerate skeletons')
    data = json.loads(args.pose.read_text(encoding='utf-8'))
    if isinstance(data, list):
        if len(data) != 1:
            raise ValueError('Pass a single frame')
        data = data[0]
    people = data['people'][0]
    values = people['pose_keypoints_2d']
    points = [tuple(values[i:i + 3]) for i in range(0, len(values), 3)]
    people['pose_keypoints_2d'] = [value for point in scale(points, args.factor) for value in point]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    if args.render:
        from openpose_reference import render
        render(data).save(args.out.with_suffix('.png'))


if __name__ == '__main__':
    main()
