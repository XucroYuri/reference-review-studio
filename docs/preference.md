# Feedback-driven character preferences

For each character, the user can compare real source photos and generated samples in one project. Give every item a stable ID and a `role`. Add a `version` only if you want independent preferences for an identifiable era or character variant. Put real photo albums and generation runs in distinct `batch` values so groups can be held out. Mark any adjacent frames and reference descendants as the same evaluation group when designing a split. The current CLI holds out one `batch` at a time; choose a batch without training duplicates or near duplicates.

Take three separate measurements. The real-image identity check answers whether the candidate appears to depict the intended person or character. The human `像 / 不像` records recognition and taste, which may favor a subset of real examples. Prompt and pose ratings describe particular generation requirements. Save notes on differences such as apparent age, makeup, facial proportions, styling, or retouching. The overall decision has no fixed equation relating it to star ratings.

## Fit an exploratory direction

First collect positive and negative examples for the same role and optional version. Include real images across albums and times, along with diverse generated samples. With the local embedding backend installed, export feedback from the review UI and run:

```sh
python tools/score.py --project .local/review --model /path/to/checkpoint \
  --vectors .local/review/vectors.json
python tools/preference.py --feedback .local/review-feedback.json \
  --vectors .local/review/vectors.json --holdout-batch holdout_album \
  --out .local/review/preference.json
```

For each group, the tool compares the mean of unit vectors from the `yes` and `no` examples and normalizes their difference. It ranks unjudged samples by signed projection relative to the midpoint, reporting any imported face evidence alongside the value. The score has no probability or star interpretation. Small or one-sided groups are recorded as insufficient feedback. The default minimum of three samples per label enables a pilot ranking and is too small to establish generalization. Balanced accuracy is reported only when the chosen held-out batch contains both decisions.

## Feed the next generation

Rank existing reference candidates only after confirming identity and acceptable source quality. Compare face-only and fuller crops in separate embedding spaces in future runs. The included scorer exports whole-image embeddings, so a learned direction can capture a photographer, wardrobe, angle, era or background. Check across albums and camera views before acting on it. Keep a spread of poses, expressions and wardrobes among high-ranking results. Repeat generation with changed references or one targeted prompt variable at a time, then bring those results back for feedback. Preserve the real identity anchors while moving toward the preferred visual direction.

This implementation is a lightweight ranker for a single reviewer's decisions. For a trained aesthetic or preference model, use a larger, balanced feedback set with independent holdouts. Prefer matched comparisons between two same-role images with similar composition, compare the learned model with the simple centroid baseline, and track generalization across production batches. Use verified reference-guided training and manual review to confirm an improvement. Keep embeddings, judgments and any fitted directions in local storage.
