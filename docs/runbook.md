# Operator runbook: from clone to a verified training set

This runbook is the shortest honest path from a fresh clone to a dataset you can train on. It assumes a local gallery of real photos and a ComfyUI-style reference-edit workflow. Nothing here uploads your media: the desk binds to loopback, the scorer runs locally or on your own host, and the dataset builder copies with verification.

## 0. Prerequisites

- Python 3.10+ for the desk and tools. Pillow, OpenCV, onnxruntime and numpy are optional per tool (the review server runs without them; thumbnails fall back to full images).
- A local SCRFD 10G ONNX checkpoint for the album desk and body measurement (for example insightface `buffalo_l/det_10g.onnx`).
- Optional: a local multimodal EmbeddingGemma 2 checkpoint and a GPU for automated text-contrast evidence; optional YOLO11n-pose weights for measured body evidence.
- Your original photos in folders you own, and a reference-edit workflow that writes PNGs with prompt metadata.

## 1. Clone and smoke-test

```sh
git clone https://github.com/XucroYuri/reference-review-studio.git
cd reference-review-studio
python -m unittest discover -s tests -p 'test_*.py'
python examples/make_demo.py .local/demo
python app.py --project .local/demo
```

Open http://127.0.0.1:8765, click through one sample with the keyboard, then press `Ctrl+C`. If the demo works, the UI is functional; everything else is your data.

## 2. Pre-annotate framing, then import your batches

```sh
python tools/infer_framing.py .local/review/project.json        # dry run: look at framing counts
python tools/infer_framing.py .local/review/project.json --write
```

Only explicit camera language is classified; contradictory prompts stay unknown and stay reviewable. `tools/import_comfy.py` creates `project.json` items with seed, image hash, workflow hash and model names from PNG metadata. Keep item IDs stable across re-imports.

## 3. Review

Start the desk with your project, albums and optional re-check sampling:

```sh
python app.py --project .local/review \
  --album-root /path/to/photo-libraries \
  --album-model /path/to/det_10g.onnx \
  --recheck-rate 0.1 --recheck-seed v1
```

Workflow rules that keep labels usable:

1. Fill the operator name once (`评审人`).
2. Per sample: `像/不像` is the inclusion decision; star-rate only dimensions with visible evidence. `Shift+A` only fills pending dimensions that already have an AI rating; `Shift+N` marks the crop's invisible dimensions as `不适用`; neither overwrites earlier human decisions.
3. Leave `待判断` instead of guessing. Mark `不适用` rather than scoring an absent region.
4. Expect `需复核` badges on sampled items: press `R`, the prior decision is hidden, decide again. The re-check is how label stability is measured.

## 4. Check readiness before believing anything

```sh
python tools/project_report.py .local/review --json .local/status.json
```

The report must show:

- every batch with `判断 == 总数` before a dataset pass is considered complete;
- `默认门槛通过 > 0` — approved samples must also meet the star floors you plan to use;
- no missing evidence dimensions unless you accept manual judgments there;
- `校准配对 > 0` before reading any AI kappa;
- re-check rows once stability matters.

## 5. Calibration and stability

```sh
curl -s http://127.0.0.1:8765/api/export -o .local/feedback.json
python tools/calibrate.py .local/feedback.json --out .local/calibration.json
python tools/self_agreement.py .local/feedback.json --out .local/stability.json
```

Minimums that prevent self-deception: ~30 paired decisions per dimension across at least two batches before refitting cutoffs; `--min-pairs` (default 5) marks thin data `insufficient`; do not turn a face threshold into a dataset gate. See [calibration](calibration.md) and [evaluation](evaluation.md#blind-re-check-for-label-stability).

## 6. Assemble the dataset

Write `.local/dataset-spec.json` (example in [dataset](dataset.md)):

- `generated.require_likeness: true` and star floors such as `{"artifacts": 3}`;
- `generated.require_stable: true` when you use re-checks, so flipped `像/不像` samples stay out;
- `real.manifests`: album exports with hashes from the album desk;
- `split.val_fraction` and `dedupe.near_duplicate_hamming` (6 is conservative).

```sh
python tools/build_dataset.py --spec .local/dataset-spec.json
```

Then verify what was produced:

```sh
python tools/verify_dataset.py .local/datasets/anran-v1 --json .local/verify.json
```

## 7. Acceptance checklist for "stable and reliable"

Treat a dataset as usable only when all of these are true:

- [ ] `verify_dataset.py` exits 0 with no errors; warnings understood (an empty validation split means you need another album or batch).
- [ ] `summary.json` `skipped_reasons` reviewed item by item category; no unexplained category.
- [ ] Every sample has `sha256`, bytes and dimensions in `manifest.jsonl`; captions exist where the trainer expects them.
- [ ] No group appears in both `train` and `val`; no duplicate content; `lists/*.txt` match the manifest.
- [ ] Provenance present enough to reproduce a shot (seed/workflow hash/model names where the generator recorded them).
- [ ] Human labels are yours and stable: no `待判断` in the gate path; re-check flips resolved or excluded.
- [ ] Body/silhouette coverage comes from real photos; generated full-body samples are not treated as body-accurate. See [dataset composition](dataset-composition.md).
- [ ] Calibration is above noise for any AI signal you still rely on; otherwise keep it as evidence only.

## 8. Known limits

- AI evidence cannot be a gate. It is a suggestion plus rationale; every build decision re-reads human rows.
- Expression scores stay withheld until a per-dimension calibration supports them.
- Measured body evidence is comparative, estimator-inflated and never becomes stars.
- Artifact scoring is human work; there is no automatic detector.
- The desk is single-operator by default; the optional reviewer name prepares multi-reviewer exports but agreement tooling assumes deliberate re-checks.

## 9. Tool map

| Step | Tool |
|---|---|
| Album indexing, conversation crops, exports | `app.py` `/albums`, `albums.py`, `album_detector.py` |
| Import generated PNGs | `tools/import_comfy.py` |
| Framing and applicability | `tools/infer_framing.py` |
| Text-contrast evidence | `tools/score.py` |
| Measured body evidence | `tools/body_measure.py` |
| Readiness report | `tools/project_report.py` |
| AI/human agreement | `tools/calibrate.py` |
| Label stability | `tools/self_agreement.py` |
| Dataset assembly | `tools/build_dataset.py` |
| Dataset verification | `tools/verify_dataset.py` |
| Feedback summaries | `tools/summarize_feedback.py` |
