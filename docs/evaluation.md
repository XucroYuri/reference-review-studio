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

The export stores the independent decision under `likeness`, its revisions under `likeness_changes`, and the AI evidence displayed when the decision was made. The summary highlights human/AI disagreements using an exploratory three-star face threshold. Review those cases against the notes and visual evidence before making a pipeline change.

## Use human feedback to calibrate

1. Sample across batch, identity, angle, expression and score range. Record evidence on changes and uncertain or inapplicable cases.
2. Compare model and human decisions per dimension. Keep independent reviewer and batch holdouts where possible. Check face separately for each angle and verify prompt contrasts isolate one feature.
3. Inspect low-human examples and repeated corrections with the summary CLI. Notes are hypotheses for changing reference selection, crop, composition control, or a prompt variable.
4. Revise one knob at a time and run matched-seed controls. Refit rating cutoffs only after sufficient paired evidence. Use ordinal error and agreement distributions, or weighted kappa with an independent review set.

The exported feedback is intended for experiment design and calibration. It includes all recorded revisions, with automatic evidence at the time of the edit. The app preserves each human decision and never derives a training approval from a star total.
