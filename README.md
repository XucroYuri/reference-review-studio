# Reference Review Studio

本地评审基于参考图生成的角色训练集。全屏并排查看生成图和参考图，按批次、角色或关键词找图。每张图按一次 `1`–`5` 做一个五级偏好决定：`1 很像/喜欢`、`2 有些像/不喜欢`、`3 有点儿像/可选`、`4 不够像/不喜欢`、`5 完全不像/很不喜欢`。它同时表达身份相似度和观感偏好；系统只在仍待审、且已有整数 AI 证据的维度上写入「系统」初值，人工改分永远优先。其余细节收进按需面板，再将复核记录导回下一轮实验。Local-first, no account required. The review UI is in Simplified Chinese.

## Quick start

Requires Python 3.10+. The review server and synthetic demo use the standard library.

```sh
# From your cloned reference-review-studio checkout:
python3 app.py
```

With no arguments the desk opens the current project or `.local/review`, then falls back to a reusable synthetic project in `.local/demo`. To choose another project, pass `--project PATH`.

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Compare the images and press `1`–`5` to record a preference. Every level saves immediately. After level 2, select **补充原因** to add a reason for the saved sample. Press the same level again to clear it, or `U` to undo the last change, including its system defaults. The desk remembers your last sample. `←`/`→` move between samples, `D` opens dimensions, `I` shows details, `Q` opens the queue, and **搜索** (`⌘K`/`Ctrl+K`) finds commands and samples. On a narrow screen, use **看参考图** and the on-screen navigation. The example AI score is a fixture. **导出复核记录** downloads saved decisions, evidence and history for the whole local project, including when a filter is active. See [interaction and motion](docs/interface.md).

From **样片队列**, open **整理队列与批次** to view judgment counts in a chart or table, browse previews and reorder whole batches. Reordering is local to the browser and offers Undo and restore-import-order. The workspace loads on demand. **返回评审台** restores this tab’s review filters. **打开样片** goes directly to the chosen sample. Blind reviews stay in a separate **待复核** group until submitted.

Local HTTP clients can read `project_key` from `GET /api/project` or `GET /api/albums/status`. Send that key with each `POST /api/...` in the `X-Review-Project` header or the JSON `project_key` field. A missing or outdated key returns HTTP 409 before starting a job or changing a review. Keep the original key when retrying an operation. After upgrading the server, refresh an older open tab to load the matching client.

## Review your own batches

Prepare `project.json` in a data directory outside the tracked source, or use `.local/`. Copy assets next to the manifest or explicitly allow the folders that contain them. Example:

```json
{
  "title": "Character review",
  "items": [{
    "id": "pilot:01",
    "batch": "Pilot",
    "role": "My character",
    "title": "Reading by a window",
    "image": "outputs/01.png",
    "references": [{"image": "references/front.png", "label": "Identity reference"}],
    "prompt": "Chest-up portrait, seated reading by a window, navy cardigan.",
    "applicability": {"legs": false},
    "checks": {"wardrobe": {"target": "navy cardigan", "alternative": "red cardigan"}}
  }]
}
```

An optional `asset_roots` array allows specific absolute or project-relative roots. The server resolves symlinks and serves only listed images within these roots. Use stable item IDs to preserve reviews across successive imports. The implicit root is the project directory.

To create or extend a project from ComfyUI PNG metadata:

```sh
python -m pip install Pillow
python tools/import_comfy.py --outputs output/pilot --inputs input \
  --project .local/review --batch pilot --role character_a
python app.py --project .local/review
```

The importer uses the matching `SaveImage` graph branch when identifiable and fills out the framing and applicable dimensions when the prompt has clear camera language. Dynamic references and ambiguous multi-prompt graphs can be attached in the manifest. Use image crops, not filesystem-specific workflow paths, as the review evidence.

## Operator runbook

The [operator runbook](docs/runbook.md) walks from a fresh clone through review, calibration, dataset assembly and verification, and ends with an acceptance checklist for a usable training set.

## Check project readiness

```sh
python tools/project_report.py .local/review --json .local/status.json
```

The report shows judged counts per batch, evidence coverage per dimension, which approved items meet the dataset's star floors, how many human/AI pairs exist for calibration, and re-check flips. It exits 0 and only describes state; the dataset builder remains the authority. See [project readiness](docs/status.md).

## Check whether AI evidence agrees with you

Automatic scores are evidence, not labels. For label stability use `--recheck-rate`; sampled items open blind automatically, then `tools/self_agreement.py` on the export.  After a review pass, compare them with the human decisions before trusting or refitting them:

```sh
curl -s http://127.0.0.1:8765/api/export -o feedback.json
python tools/calibrate.py feedback.json --out calibration.json
```

The report gives paired counts, exact/within-one agreement, error direction, quadratic weighted kappa, a per-score mapping table and an exploratory face-threshold sweep. It marks insufficient samples as insufficient instead of inventing a threshold. See [AI agreement and calibration](docs/calibration.md).

## Assemble a training dataset

Review decisions and album exports are not yet a dataset. `tools/build_dataset.py` applies explicit gates (human `像` decisions plus optional star floors), hashes every copied file, assigns whole groups to train/validation, drops exact and near duplicates, writes captions and a manifest with provenance, and records every exclusion:

```sh
python tools/build_dataset.py --spec .local/dataset-spec.json
```

See [assemble a training dataset](docs/dataset.md) for the spec and output layout, and run `python tools/verify_dataset.py <dataset-dir>` before training.

## Body and proportion fidelity

Face-only references tend to average body proportions. A local multimodal embedding model can map each character's full-body photos to a fuzzy body profile, inject framing-aware body clauses, and audit whether pose guides leak their own body. See [body and proportion fidelity](docs/body.md); the tools are `tools/body_profile.py`, `tools/body_prompt.py` and `tools/body_consistency.py`. `tools/body_measure.py` measures YOLO pose + SCRFD face indices on generated images and attaches the comparison with real-photo anchors as evidence without a star suggestion; see [measured body evidence](docs/body-measure.md).

## Optional local AI scoring

Use a locally installed **multimodal EmbeddingGemma 2** checkpoint, not a text-only embedding checkpoint. The scorer uses `sentence-transformers`, PyTorch, NumPy and Pillow. Install versions supported by your checkpoint and platform, then run:

```sh
python -m pip install 'sentence-transformers>=6.3' torch numpy Pillow
python tools/score.py --project .local/review --model /path/to/local/checkpoint --device cpu
```

The tool reads only enabled checks, records raw cosine values, and writes `auto.json` in place. Reload the browser to see updated suggestions. Every output is a provisional **ordinal suggestion** from either an image/text contrast or a paired region contrast. For detailed configuration and interpretation, see [scoring and calibration](docs/evaluation.md).

Summarize reviewer corrections and collect low-scoring examples for prompt and reference selection changes:

```sh
python tools/summarize_feedback.py path/to/review-feedback.json
```

See [feedback-driven character preferences](docs/preference.md) for a pilot ranker that derives a local direction from `像 / 不像` judgments and compares it with separate identity evidence. See [dataset composition rules](docs/dataset-composition.md) for which axis should come from real photos versus generated images, and [workflow and experiment handoff](docs/workflow.md) for a repeatable pipeline from gallery, references and poses to generation, review and feedback. The public project contains source, documentation and procedural demo assets. Trained weights, private photo data, scores and reviewer notes are local project artifacts.

## Verification

`python -m unittest discover -s tests` checks storage, evaluation and dataset handoff. `tests/browser_smoke.py` exercises review and album workflows with disposable projects, and can run the Chromium, Firefox, WebKit and axe-core matrix. The [design directory](design/) contains the editable Penpot prototype and a component state preview.
