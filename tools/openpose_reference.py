"""Render an OpenPose COCO-18 body JSON as an identity-free Qwen image reference."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

LIMBS = ((1, 2), (2, 3), (3, 4), (1, 5), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10),
         (1, 11), (11, 12), (12, 13), (1, 0), (0, 14), (14, 16), (0, 15), (15, 17))
COLORS = ('#ff0000', '#ff5500', '#ffaa00', '#ffff00', '#aaff00', '#55ff00', '#00ff00', '#00ff55',
          '#00ffaa', '#00ffff', '#00aaff', '#0055ff', '#0000ff', '#5500ff', '#aa00ff', '#ff00ff', '#ff00aa')


def render(data):
    if isinstance(data, list):
        if len(data) != 1:
            raise ValueError('Select one frame from the DWPose JSON export')
        data = data[0]
    width, height = (int(data[key]) for key in ('canvas_width', 'canvas_height'))
    if min(width, height) < 64 or max(width, height) > 4096:
        raise ValueError('Canvas dimensions must be between 64 and 4096 pixels')
    if len(data['people']) != 1:
        raise ValueError('Supply one person in OpenPose COCO-18 format')
    values = data['people'][0]['pose_keypoints_2d']
    if len(values) != 54:
        raise ValueError('Expected 18 (x, y, confidence) joint triples')
    points = [tuple(values[i:i + 3]) for i in range(0, len(values), 3)]
    if sum(c > 0 for _, _, c in points) < 6:
        raise ValueError('Fewer than six visible joints')
    if all(0 <= x <= 1 and 0 <= y <= 1 for x, y, c in points if c > 0):
        points = [(x * width, y * height, c) for x, y, c in points]
    stroke = max(2, round(min(width, height) / 64))
    radius = max(2, round(stroke * 7 / 12))
    work = Image.new('RGB', (width, height), 'black')
    draw = ImageDraw.Draw(work)
    for (start, end), color in zip(LIMBS, COLORS):
        a, b = points[start], points[end]
        if min(a[2], b[2]) > 0:
            draw.line((a[:2], b[:2]), fill=color, width=stroke)
    for index, (x, y, confidence) in enumerate(points):
        if confidence > 0:
            draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=COLORS[index % len(COLORS)])
    return work


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pose', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.pose.read_text(encoding='utf-8'))
    render(data).save(args.out)

if __name__ == '__main__':
    main()
