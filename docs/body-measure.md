# Measured body evidence (no star suggestion)

Generated images can carry a **measurement** for the three body dimensions even though the model's own body prior limits how much those edits can change proportions. `tools/body_measure.py` measures generated images with the same formulas used for real-photo anchors and attaches the comparison as evidence only: `score` stays `null`, so it never becomes a training gate.

## Why measurement instead of an embedding score

Text archetypes and image similarity were not discriminative enough for numeric proportions. Pose keypoints plus a face box are a different signal: they produce explicit indices that can be compared with the same indices measured on real photos. The estimator inflates the absolute head-to-body index, so **only compare like-for-like**: generated images against anchors produced by the same pipeline, never against anatomical truth.

## Requirements

- A YOLO11n-pose checkpoint (`--weights`, defaults to `yolo11n-pose.pt`, downloaded by Ultralytics).
- The local SCRFD 10G ONNX used by the album desk (`--detector`).
- `pip install ultralytics opencv-python onnxruntime numpy numpy` as needed; the merge mode works with the standard library only.
- An anchor file produced by the same measurement code on real photos:

```json
{
  "anran": {
    "n": 51,
    "metrics": {
      "shoulder_head": {"mean": 0.711, "std": 0.275, "n": 51},
      "hip_shoulder": {"mean": 0.632, "std": 0.125, "n": 51},
      "leg_torso": {"mean": 1.516, "std": 0.596, "n": 51}
    }
  }
}
```

## Measure

```sh
python tools/body_measure.py --project .local/review --mode measure \
  --detector ~/.insightface/models/buffalo_l/det_10g.onnx \
  --out .local/body-metrics.json
```

It keeps only images with one person, a confident shoulder pair, confident ankles and a detected face. Chest-up crops fail the ankle gate by design — those dimensions are handled by `applicability` instead of guessed.

## Attach evidence

```sh
python tools/body_measure.py --project .local/review --mode attach \
  --metrics .local/body-metrics.json --anchors .local/real-anchors.json \
  --summary .local/body-evidence.json --write
```

Each dimension receives:

- `score: null` (withheld),
- `target`: the anchor mean ± std and sample count,
- `alternative`: this image's index and its delta,
- `raw`: metric, item value, anchor, delta and `head_body`/`hip_head` for context,
- `method`: `YOLO11n-pose + SCRFD 实测 · 角色实拍锚点对照（未给星级建议）`.

`applicability: false` dimensions are skipped. Existing evidence is never overwritten; the run reports how many candidates were skipped. A backup `auto.json.bak` is written before `--write`.

## Read it correctly

- Use it to see **whether a generated body moved toward the character's real anchors**, not to certify a body.
- One item's delta against the sampler mean is noisy; read the distribution after several items and check `anchor_n`.
- Generated full-body proportions are a model prior; body/silhouette training material should still come from real photos. See [dataset composition](dataset-composition.md) and [body](body.md).
- Never convert this evidence into stars automatically. If you want body stars, review them yourself with the anchors in view.
