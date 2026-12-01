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

## 2. Import your batches and check framing

```sh
python tools/infer_framing.py .local/review/project.json        # dry run: look at framing counts
python tools/infer_framing.py .local/review/project.json --write
```

`tools/import_comfy.py` creates items with seed, image hash, workflow hash and model names from PNG metadata. It fills framing and applicable dimensions from clear camera language. Use the commands above for an existing or manually assembled manifest. Keep stable IDs across imports so earlier decisions remain attached.

## 3. Review

Start the desk with your project, albums and optional re-check sampling:

```sh
python app.py --project .local/review \
  --album-root /path/to/photo-libraries \
  --album-model /path/to/det_10g.onnx \
  --recheck-rate 0.1 --recheck-seed v1
```

Workflow rules that keep labels usable:

1. To attribute a review to an operator, enter their name under 筛选与设置 → 评审偏好. The desk remembers it.
2. Per sample: press `1`–`5` and the desk advances:
   - `1 很像 · 喜欢`
   - `2 有些像 · 不喜欢`. The choice saves immediately. Use **补充原因** to add a reason for that sample, including after the desk advances.
   - `3 有点儿像 · 可选`
   - `4 不够像 · 不喜欢`
   - `5 完全不像 · 很不喜欢`

   The level is one ordinal preference label; the desk derives `likeness` as yes for 1–2, pending for 3, no for 4–5. `generated.exclude_aesthetic_dislike` (default `true`) excludes level 2 (`像但不喜欢`) from training; levels 4–5 are already excluded by `likeness = no`. `U` undoes the whole action, including its system defaults. Repeating the selected level on a regular pass clears the preference.
3. On levels 1–2, the server fills still-pending dimensions that already have an integer AI score, written with reviewer `系统` and visible in `D` as `系统 4 星`. Human edits always replace system rows. There is no automatic artifacts score: rate 技术瑕疵 in `D` when a gate needs it, or add `generated.require_human` to reject system defaults for a dimension.
4. Inspect only when needed: `D` dimensions (`←`/`→` choose, `0`–`5` score, `X` not applicable, `A` adopt AI), `I` prompt/evidence/hashes, `Q` queue, click the generated image for full size. Mark `不适用` rather than scoring an absent region.
5. Sampled re-checks open blind automatically. Any of the five levels, including an unchanged decision, records a completed re-check. Undoing the re-check restores the previous judgment and reopens the blind task.

## 4. Check readiness before believing anything

```sh
python tools/project_report.py .local/review --json .local/status.json
python tools/aesthetic_report.py .local/review --json .local/aesthetic.json
```

The report must show:

- every batch with `判断 == 总数` before a dataset pass is considered complete;
- `按评审标签预计通过 > 0` — approved samples must also meet the star floors you plan to use;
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
python tools/build_dataset.py --spec .local/dataset-spec.json --dry-run
python tools/build_dataset.py --spec .local/dataset-spec.json
```

The builder checks required album inputs and verifies the staged output before publishing. Save the standalone verification report with your handoff when needed.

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

- Dataset qualification uses the recorded review and configured star floors. Use `generated.require_human` for dimensions where a system default is insufficient.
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
