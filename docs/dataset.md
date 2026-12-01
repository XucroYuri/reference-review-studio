# Assemble a training dataset

The review export is feedback, not a dataset: it has decisions and AI evidence, but no file hashes, splits, captions or a consumable directory layout. `tools/build_dataset.py` turns the decisions in a review project plus the reviewed exports from the album desk into a directory a trainer can read.

## What the builder guarantees

1. **Explicit gate.** A generated sample is included only when a human made the judgment the spec requires: `像`, plus any minimum star scores. AI evidence is never an inclusion gate.
2. **Content integrity.** Every copied file is hashed before and after copying; a mismatch aborts the build. The manifest carries sha256, bytes and pixel dimensions for each sample.
3. **Visible-evidence labels.** `applicability: false` dimensions are not treated as missing scores. If a spec requires `artifacts >= 3`, a crop that cannot support it is skipped rather than guessed.
4. **Split safety.** Splits are assigned per group, never per sample: whole batches of generated work and whole albums of real photos stay on one side, so near-duplicate frames and the same shooting session cannot straddle train and validation.
5. **Dedupe.** Exact duplicates are dropped by sha256. Near-duplicates are grouped by a 64-bit difference hash with a conservative Hamming threshold (6 by default), the first copy is kept and the rest are recorded in `skipped.jsonl`. Because duplicates are dropped from both sides, no duplicate can leak across a split.
6. **Reproducibility.** Splits are deterministic from a seed and the group names; `summary.json` records sha256 digests of the spec inputs (`project.json`, `auto.json`, `reviews.sqlite3`, album manifests).

## Spec

```json
{
  "out": ".local/datasets/anran-v1",
  "project": ".local/review",
  "generated": {
    "require_likeness": true,
    "min_scores": {"artifacts": 3},
    "caption": "title"
  },
  "real": {
    "manifests": ["training-exports/dataset-abc123/manifest.jsonl"],
    "include_crop": true,
    "include_original": false,
    "role": "from_album",
    "caption_template": "{role} 实拍 {kind}"
  },
  "split": {"val_fraction": 0.2, "seed": "v1"},
  "dedupe": {"enabled": true, "near_duplicate_hamming": 6}
}
```

| Field | Meaning |
|---|---|
| `out` | Output directory. Refuses to overwrite without `--force`. The builder verifies a sibling staging directory before publishing and restores the previous output if publication fails. |
| `project` | Review project directory (`project.json`, `auto.json`, `reviews.sqlite3`). Optional if album manifests are supplied. |
| `generated.require_likeness` | Default `true`: only `像` decisions are eligible. Set `false` only for a deliberately unlabeled pool. |
| `generated.require_stable` | Default `false`. When `true`, a sample whose blind re-check flipped the `像/不像` decision is skipped as `unstable_likeness` until a clearer decision is recorded. |
| `generated.exclude_aesthetic_dislike` | Default `true`. A five-level `2 · 有些像/不喜欢` item is skipped with reason `aesthetic_dislike`. Levels 4–5 are already excluded by the derived `likeness = no`; level 3 is derived as `pending`. Set `false` only when the aesthetic flag should not affect the training set. |
| `generated.require_human` | Dimensions that must carry a human rating, not a system default. `min_scores` otherwise accepts any rated row, including desk-written `系统` rows for dimensions with integer AI evidence. List those dimensions here (for example `["face"]`) when the gate must be purely human. 技术瑕疵 is never auto-filled. |
| `generated.min_scores` | Human star floors, e.g. `{"artifacts": 3}`. A missing or `待复核` score skips the sample with a reason. |
| `generated.caption` | `title`, `prompt`, `structured` or `none`. `structured` composes role, framing, pose, expression, wardrobe and scene from the review item's checks when present and strips image tokens and reference boilerplate; `prompt` copies raw text and still contains image tokens. |
| `real.manifests` | Album desk `manifest.jsonl` paths (schema 2 with hashes). A missing manifest, missing selected asset or changed asset hash stops the build before publication. |
| `real.include_crop` / `include_original` | Emit the square crop and/or the untouched original. |
| `real.role` | `from_album` derives the role from the first album path segment; otherwise a fixed string. |
| `real.caption_template` | `{album}`, `{role}`, `{kind}` (`crop`/`original`), `{note}`. |
| `split.val_fraction` | Share of samples targeted for validation, reached by whole groups. `0` keeps everything in train. |
| `dedupe.near_duplicate_hamming` | 0–64. Lower is stricter. `6` groups only truly near-identical frames; large libraries may need 2–3. |

## Output

```text
out/
  images/00001_train_gen-gen_a.png     copied sample
  images/00001_train_gen-gen_a.txt    caption sidecar (when non-empty)
  manifest.jsonl                      one JSON record per sample
  lists/train.txt  lists/val.txt      relative image paths for trainers
  summary.json                        counts, gates, skipped reasons, input hashes
  skipped.jsonl                       one record per excluded candidate with reason
```

A manifest record:

```json
{
  "id": "gen:multi:anran:1",
  "split": "train",
  "source": "generated",
  "role": "安然 anran",
  "group": "generated|安然 anran|多角度基线",
  "path": "images/00001_train_gen-gen_a.png",
  "sha256": "…",
  "bytes": 1234567,
  "width": 1024,
  "height": 1024,
  "caption": "01 · 正面平视，鼻尖朝向镜头",
  "origin": "/path/to/comfy/output.png",
  "provenance": {"seed": 1234, "framing": "chest", "applicability": {}, "batch": "...", "title": "...", "prompt": "...", "references": []},
  "gate": {"likeness": 1, "scores": {"artifacts": 5}}
}
```

`gate.reviewer` records the optional operator name stored with the approving likeness decision; `gate.scores` keeps the human star floor values. Real samples carry the album manifest fields as provenance (`source`, `album`, `crop`, `source_sha256`, `width`, `height`, `reason`, `override`) and `gate.source_sha256` records the original photo hash. `origin` always points at the input file the copy came from; it is not portable across machines, so use `sha256` as the durable identity.

## Preview and verify

Use `--dry-run` to see split counts, sources and exclusion reasons before writing files. A successful build runs the verifier on the staged output before publishing.

```sh
python tools/build_dataset.py --spec .local/dataset-spec.json --dry-run
python tools/build_dataset.py --spec .local/dataset-spec.json
python tools/verify_dataset.py .local/datasets/anran-v1 --json .local/verify.json
```

`tools/verify_dataset.py` recomputes every sha256 and byte count, checks that each manifest row has a file, that IDs are unique and content is not duplicated when deduplication is enabled, that a group never appears in both splits, that `lists/train.txt` and `lists/val.txt` match the manifest, that captions have their sidecar file, and that `summary.json` agrees with the actual counts. It exits non-zero on errors and reports an empty validation split as a warning, not a pass.

Check `summary.json`: `counts`, `skipped_reasons`, `split.val_groups` and `split.note`. A single group cannot produce a validation set — the builder says so instead of silently choosing random samples. Add a second album or batch before training anything you intend to validate.

## Limits

- The builder never invents labels. If `require_likeness` is on and the review desk has no decisions, the build fails for the generated pool and only real selections remain. Review first.
- Captions stay mechanical. Titles, prompts and templates are placeholders; use a captioning stage or manual edits for a final LoRA.
- Near-duplicate detection is conservative: it removes true near-identical frames but can also reject valid similar poses. Inspect `skipped.jsonl` before raising the threshold.
- Without Pillow, exact-hash dedupe still works but dimensions are not recorded and near-duplicate detection is disabled; `summary.json` carries a warning.
- Body proportions and identity come from the real-photo pool; do not treat generated full-body samples as body-accurate even when their gate passed. See [dataset composition](dataset-composition.md).
- The builder is not a trainer and does not convert formats. PNG crops are copied as produced by the album desk; most trainers also accept WebP/JPEG if you convert them yourself.
