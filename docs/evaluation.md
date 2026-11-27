# Evaluation rubric and calibration

Use a six-category Likert-type ordinal scale. Each dimension has its own decision. Scores are ordered labels and may differ between dimensions and models. Zero means the visible evidence contradicts the target. Mark `不适用` when a region does not appear in comparable outputs and references. `待复核` is an unfinished decision.

| Stars | Decision | Example for a visible pose |
|---|---|---|
| 0 | Contradicts the key requirement | Standing when the action requires sitting |
| 1 | A minor cue matches | Bent knee visible, but wrong base pose and support arm |
| 2 | Some cues match with major deviations | Sitting, but wrong limb arrangement or support point |
| 3 | Most cues match with visible variation | Main action correct, one significant limb off |
| 4 | Very close with a small discrepancy | Only wrist angle differs |
| 5 | Fully matches the available visual evidence | Action, limb arrangement, and visible support relationships all agree |

Judge face features against comparable angles and lighting. Evaluate upper body, waist/hips and legs only when the reference provides evidence for the visible region. Clothes, foreshortening and occlusion can invalidate a body comparison. Use reference alternatives to separate expression, outfit, angle, framing and identity. Treat fictional character identity as visually observable design features.

`技术瑕疵` (technical artifacts) is a separate dimension for hands, limb connections, garbled text, smudges and stitching. A beautiful face with six fingers must not pass only because the face and pose scores are high. It is reviewable on every crop.

## Framing-aware applicability

A crop can only support labels for the regions it shows. `tools/infer_framing.py` reads the camera clause in the prompt (full-body, chest-up, waist-up, head-and-shoulders) and writes an explicit `framing` and `applicability` map into `project.json`:

| Inferred framing | upper_body | waist_hips | legs | pose |
|---|---|---|---|---|
| full body | yes | yes | yes | yes |
| waist / knee / thigh crop | yes | yes | no | yes |
| chest-up | yes | no | no | no |
| head and shoulders | no | no | no | no |

Unset dimensions stay reviewable. A `false` entry means "this crop cannot support that label": the desk shows the hint, marks the row with an amber edge, and offers `不适用` as the natural action. It is guidance, not a lock — an explicit override is always allowed and recorded. Prefer unannotated framing over a guessed one; the tool prints how many prompts it could not classify. Preserve manual `applicability` edits by running without `--force` unless you mean to replace them.

## Automatic checks

Text checks provide a target and a plausible failure cue for the same dimension. The model embeds both texts and one generated image into a common space. The scorer records both cosines and their difference. Bins split at `-0.06, -0.025, 0.015, 0.05, 0.09`. These are initial engineering cutoffs. They require calibration with your domain and contrast set. A contrast against an obviously unrelated alternative can exaggerate confidence. Use close alternatives and narrow checks. For overall prompt adherence, a single contrast is only suitable for triage.

For narrow text checks such as expression, an optional `output_crop` beside `target` and `alternative` limits the image embedding to the relevant visible region.

For a visible body or face region, supply two comparable real examples and independent normalized `[left, top, right, bottom]` crop boxes. The control should be the same region with similar lighting, angles and clothing but the relevant feature visibly differs. Do not substitute an unrelated full image. The region similarity score captures appearance and is affected by stance and styling.

```json
{
  "checks": {
    "upper_body": {
      "paired_crops": {
        "output_crop": [0.18, 0.30, 0.82, 0.65],
        "reference": {"image": "refs/same.png", "crop": [0.20, 0.30, 0.84, 0.67]},
        "control": {"image": "refs/control.png", "crop": [0.22, 0.31, 0.83, 0.65]}
      }
    }
  }
}
```

Existing validated face signals can be imported separately in `auto.json`. The schema is a mapping of item ID → dimension → `{score, method, raw, provisional}`. `target`, `alternative`, and `margin` are optional evidence fields. Set `score` to `null` to preserve raw evidence while withholding a star suggestion for an uncalibrated dimension. Use one actual identity metric, record its provenance and avoid assigning a face score from a global embedding alone.

## Overall character recognition

Use the separate overall judgment `像` (yes) or `不像` (no) for any sample. Base it on your mental picture of the character and the visual impression you want for the dataset. `待判断` leaves it open. A likeness decision can be saved without any star ratings or AI outputs, and does not change their values. Add an optional reason such as overall facial impression, apparent age, style, silhouette, or aesthetics.

Every write also carries the optional operator name from the desk's `评审人` field (empty means anonymous). `ratings` rows and `changes` rows store it, and the export exposes it, so a later agreement report can group by reviewer. The export stores the independent decision under `likeness`, its revisions under `likeness_changes`, and the AI evidence displayed when the decision was made. The summary highlights human/AI disagreements using an exploratory three-star face threshold. Review those cases against the notes and visual evidence before making a pipeline change.

## Blind re-check for label stability

Labels from one operator on one pass are not automatically stable. Start the desk with a deterministic re-check sample:

```sh
python app.py --project .local/review --recheck-rate 0.1 --recheck-seed v1
```

About one in ten judged items is flagged (`需复核` badge) exactly once: the sample is a hash of the seed and the item ID, so the same seed picks the same items and the same flags survive restarts. Only items that already have a likeness decision are flagged. Open the item, press `R` (or click `复核`), and the old stars, decision and notes are hidden; every write in that mode carries `recheck=1` in the change history. Saving a likeness decision completes the re-check and clears the badge.

Then measure stability with the export:

```sh
curl -s http://127.0.0.1:8765/api/export -o feedback.json
python tools/self_agreement.py feedback.json --out self-agreement.json
```

It reports paired re-check rows per dimension (exact and within-one agreement, mean drift, transition counts) and re-check flips for `像/不像`. Use it before trusting per-dimension stars:

- exact agreement below ~80% on a dimension means the rubric wording or the evidence is ambiguous; fix the question before feeding those stars into design decisions.
- a one-star drift with high within-one agreement is normal ordinal noise.
- repeated `state` changes (e.g rated to 不适用) usually mean the crop or applicability hint is wrong.
- likeness flips should be rare for a stable mental picture; if not, the overall judgment needs a clearer written criterion.

Re-check data is also the cheapest calibration target to collect: each item costs one decision and yields one paired observation. Do not reuse the same seed for train/validation selection; re-check sampling is independent of the dataset builder's group split.

## Use human feedback to calibrate

Run `tools/calibrate.py` on the export before changing any cutoff: it reports paired counts, exact/within-one agreement, error direction, quadratic weighted kappa and a per-score mapping table, and marks thin samples as insufficient. See [calibration](calibration.md).

1. Sample across batch, identity, angle, expression and score range. Record evidence on changes and uncertain or inapplicable cases.
2. Compare model and human decisions per dimension. Keep independent reviewer and batch holdouts where possible. Check face separately for each angle and verify prompt contrasts isolate one feature.
3. Inspect low-human examples and repeated corrections with the summary CLI. Notes are hypotheses for changing reference selection, crop, composition control, or a prompt variable.
4. Revise one knob at a time and run matched-seed controls. Refit rating cutoffs only after sufficient paired evidence. Use ordinal error and agreement distributions, or weighted kappa with an independent review set.

The exported feedback is intended for experiment design and calibration. It includes all recorded revisions, with automatic evidence at the time of the edit. The app preserves each human decision and never derives a training approval from a star total.

## Keys that protect human attention

The desk is keyboard-first because a 10-dimension review costs about 14 mouse actions per sample. `0`–`5` rate the current dimension and move the cursor to the next reviewable one, `y`/`n` decide `像`/`不像` and can jump to the next unreviewed sample, `空格` records `不适用`, `←`/`→` move between samples, and `u` undoes the last saved change. `Ctrl+→` jumps to the next sample without a likeness decision. `Shift+A` fills every pending dimension that has an integer AI suggestion and is applicable to the crop; `Shift+N` records the crop's invisible dimensions as `不适用` in one step. Both touch only `待复审` rows, so earlier human overrides survive. With a complete evidence set one sample costs four operator actions instead of about fourteen. The batch selector shows judged/total per batch so unfinished work is visible before opening it.

Writes are optimistic and queued per item and dimension: a fast operator cannot lose a rating because an earlier request is still in flight. When a write fails, the row rolls back to the previous saved value and the status line carries the error; nothing is dropped silently. The revision history keeps the value each undo replaced, so undo is itself auditable.

The queue loads bounded JPEG thumbnails instead of full PNG outputs: on a 187-item project the first screen dropped from 26.4 MB of image transfer to 2.2 MB, and the live private project loads about 160 KB of thumbnails. Full-resolution images are only fetched for the side-by-side comparison.

## Export schema 3

The export keeps `automatic`, `human`, `changes`, `likeness`, `likeness_changes`, the scale and the 11-dimension dictionary. It also reports `orphan_ratings`, `orphan_changes` and `orphan_items`: decisions left in the SQLite store for item IDs that no longer exist in `project.json`. Orphan rows stay in the database (a temporarily removed item keeps its history) but are not presented as current human labels. `schema: 2` exports do not contain `artifacts` and should be re-exported rather than compared against schema 3.
