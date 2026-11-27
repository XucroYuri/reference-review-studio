"""Measure body proportions (YOLO pose + SCRFD face), then attach evidence without star suggestions."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import shutil

METRIC = {'upper_body': 'shoulder_head', 'waist_hips': 'hip_shoulder', 'legs': 'leg_torso'}
# COCO-17 keypoint order used by yolo11n-pose.
L_SHOULDER, R_SHOULDER, L_HIP, R_HIP, L_ANKLE, R_ANKLE = 5, 6, 11, 12, 15, 16


def metrics(keypoints, confidence, face_bbox, min_ankle=0.3):
    """Return body proportion indices; mirrors the real-photo anchor formulas."""
    pts = [(float(point[0]), float(point[1])) for point in keypoints]
    conf = [float(value) for value in confidence]
    if len(pts) < 17 or len(conf) < 17:
        return None
    if min(conf[L_ANKLE], conf[R_ANKLE]) < min_ankle or min(conf[L_SHOULDER], conf[R_SHOULDER]) < 0.5:
        return None
    fx1, fy1, fx2, fy2 = [float(value) for value in face_bbox]
    face_h = fy2 - fy1
    if face_h <= 0:
        return None
    head_h = face_h * 1.35
    head_top = fy1 - face_h * 0.35
    foot = max(pts[L_ANKLE][1], pts[R_ANKLE][1]) + head_h * 0.25
    shoulders_y = (pts[L_SHOULDER][1] + pts[R_SHOULDER][1]) / 2
    hips_y = (pts[L_HIP][1] + pts[R_HIP][1]) / 2
    body = foot - head_top
    if body <= 0 or hips_y <= shoulders_y:
        return None
    shoulder_width = math.dist(pts[L_SHOULDER], pts[R_SHOULDER])
    hip_width = math.dist(pts[L_HIP], pts[R_HIP])
    return dict(
        head_body=round(body / head_h, 3),
        head_body_shoulder=round((foot - shoulders_y) / head_h, 3),
        leg_torso=round((foot - hips_y) / (hips_y - shoulders_y), 3),
        shoulder_head=round(shoulder_width / head_h, 3),
        hip_head=round(hip_width / head_h, 3),
        hip_shoulder=round(hip_width / shoulder_width, 3) if shoulder_width else None)


def evidence_rows(measured_metrics, anchor_entry, applicability):
    """One evidence row per visible body dimension; score stays None."""
    anchor = anchor_entry.get('metrics', {})
    rows = {}
    for dimension, metric in METRIC.items():
        if applicability.get(dimension) is False:
            continue
        value = measured_metrics.get(metric)
        body = anchor.get(metric)
        if value is None or not body:
            continue
        delta = round(value - body['mean'], 3)
        rows[dimension] = dict(
            score=None,
            method='YOLO11n-pose + SCRFD 实测 · 角色实拍锚点对照（未给星级建议）',
            target=f'{metric} 实拍 {body["mean"]:.3f} ± {body["std"]:.3f}（n={body["n"]}）',
            alternative=f'本图 {value:.3f}（差 {delta:+.3f}）',
            raw=dict(metric=metric, item=value, anchor_mean=body['mean'], anchor_std=body['std'],
                     anchor_n=body['n'], delta=delta, head_body=measured_metrics.get('head_body'),
                     hip_head=measured_metrics.get('hip_head')),
            provisional=True)
    return rows


def attach(project, auto, measured, anchors):
    added, items, skipped_existing, skipped_unknown = Counter(), [], 0, 0
    for item in project['items']:
        record = measured.get(item['id'])
        if not record:
            continue
        anchor_entry = anchors.get(record.get('role'))
        if not anchor_entry:
            skipped_unknown += 1
            continue
        rows = evidence_rows(record['metrics'], anchor_entry, item.get('applicability') or {})
        if not rows:
            continue
        existing = auto.get(item['id'], {})
        fresh = {dimension: row for dimension, row in rows.items() if dimension not in existing}
        if not fresh:
            skipped_existing += 1
            continue
        auto.setdefault(item['id'], {}).update(fresh)
        added.update(fresh.keys())
        items.append(dict(id=item['id'], role=record['role'], added=sorted(fresh)))
    return auto, dict(measured_items=len(measured), attached_items=len(items), attached_dims=dict(added),
                      skipped_with_existing=skipped_existing, skipped_unknown_role=skipped_unknown,
                      method='YOLO11n-pose + SCRFD; anchor formulas from real photos; score withheld')


def measure(project, detector, weights='yolo11n-pose.pt', min_ankle=0.3):
    """Run pose + face detection and return {item_id: {role, metrics}}."""
    import cv2
    from ultralytics import YOLO
    from album_detector import SCRFD

    model = YOLO(weights)
    det = SCRFD(detector)
    data = json.loads((Path(project) / 'project.json').read_text(encoding='utf-8'))
    measured, failed = {}, 0
    for item in data['items']:
        image = cv2.imread(str(item['image']))
        if image is None:
            failed += 1
            continue
        result = model.predict(image, verbose=False, device='cpu', conf=0.25)[0]
        faces = det.detect(image)
        if result.keypoints is None or len(result.keypoints) != 1 or not faces:
            failed += 1
            continue
        faces.sort(key=lambda face: (face['bbox'][2] - face['bbox'][0]) * (face['bbox'][3] - face['bbox'][1]),
                   reverse=True)
        row = metrics(result.keypoints.xy[0].cpu().numpy(), result.keypoints.conf[0].cpu().numpy(),
                      [int(value) for value in faces[0]['bbox']], min_ankle)
        if not row:
            failed += 1
            continue
        measured[item['id']] = dict(role=item.get('role'), metrics=row)
    return measured, failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--mode', choices=('measure', 'attach'), required=True)
    parser.add_argument('--detector', help='Local SCRFD 10G ONNX checkpoint (measure mode)')
    parser.add_argument('--weights', default='yolo11n-pose.pt')
    parser.add_argument('--metrics', type=Path, help='Metrics JSON to attach')
    parser.add_argument('--anchors', type=Path, help='Real-photo anchor JSON with metrics.mean/std/n')
    parser.add_argument('--out', type=Path, default=Path('body-metrics.json'))
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    if args.mode == 'measure':
        if not args.detector:
            parser.error('--detector is required for measure mode')
        measured, failed = measure(args.project, args.detector, args.weights)
        args.out.write_text(json.dumps(dict(measured=measured, failed=failed), ensure_ascii=False), encoding='utf-8')
        print(json.dumps(dict(measured=len(measured), failed=failed), ensure_ascii=False))
        return
    if not (args.metrics and args.anchors):
        parser.error('attach mode requires --metrics and --anchors')
    root = Path(args.project).resolve()
    project = json.loads((root / 'project.json').read_text(encoding='utf-8'))
    auto_path = root / 'auto.json'
    auto = json.loads(auto_path.read_text(encoding='utf-8')) if auto_path.is_file() else {}
    measured = json.loads(args.metrics.read_text(encoding='utf-8'))['measured']
    anchors = json.loads(args.anchors.read_text(encoding='utf-8'))
    auto, summary = attach(project, auto, measured, anchors)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.write:
        if auto_path.is_file():
            shutil.copyfile(auto_path, auto_path.with_suffix('.json.bak'))
        auto_path.write_text(json.dumps(auto, ensure_ascii=False, indent=1), encoding='utf-8')
    if args.summary:
        args.summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
