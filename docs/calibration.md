# Check whether the AI evidence agrees with the reviewer

Automatic scores are engineering heuristics: text contrasts, embedding bins and imported face metrics. They are useful as evidence and useless as labels until you measure their agreement with human decisions. `tools/calibrate.py` does that measurement and refuses to pretend small samples are conclusive.

## What it measures

1. **Pairs** — every human star rating that was saved while an automatic score was on screen. The tool compares independent human ratings with the evidence snapshot stored in `changes`. It skips system defaults and explicit adoption of an AI suggestion.
2. **Ordinary agreement** — exact matches and matches within one star.
3. **Error direction** — mean `human - ai` and mean absolute error. A positive mean means the model is too harsh; a negative mean means it is too generous.
4. **Quadratic weighted kappa** — chance-corrected agreement on the 0–5 ordinal scale. Use it to compare dimensions and batches, not as a single quality verdict.
5. **Mapping table** — for each AI score, the human median/mean and the human score distribution, with a reliability flag once a bin has enough samples.
6. **Likeness threshold sweep** — how `face AI >= t` compares with the `像/不像` decision across t = 1–5, including balanced accuracy. This is exploratory only: a face threshold is never a training gate.

`applicability` is not guessed: a dimension with no human rating and no evidence contributes no pair. `pending` and `不适用` rows are excluded.

## Run

```sh
# From the review server: 导出复核记录 ↓ or
curl -s http://127.0.0.1:8765/api/export -o feedback.json
python tools/calibrate.py feedback.json --out calibration.json
```

The text report prints per dimension:

```text
面部特征(face): 配对 12，完全一致 42%，±1 内 83%，平均偏差 -0.33 星，加权 kappa 0.31，insufficient
  AI 4★ → 人工中位 3.0★（n=5，样本不足）
像/不像配对 9 条，exploratory
  探索性最佳阈值 face ≥ 3，平衡准确率 0.75（不可用于训练准入）
```

## How to read it

| Signal | Interpretation |
|---|---|
| `pairs` below `--min-pairs` (default 5) | `insufficient`: do not change thresholds, do not quote the kappa |
| weighted kappa < 0.2 | the automatic signal is close to noise for that dimension |
| kappa 0.2–0.4 | weak agreement; keep it as triage evidence only |
| kappa 0.4–0.6 | moderate; contrast set and cutoffs can be improved |
| kappa > 0.6 | substantial agreement; the dimension may assist ranking, still not an inclusion gate |
| mean delta far from 0 | cutoffs need direction-aware refitting |
| one AI bin dominates everything | your contrast set is too narrow or too easy; widen it |

Sample sizes that matter: per dimension, at least ~30 paired decisions spread over at least two batches before refitting cutoffs; per AI bin, 5–10 human ratings before reading a mapping row. A single session with one identity and one angle calibrates almost nothing.

## Label stability comes first

A re-check sample (see [blind re-check](evaluation.md#blind-re-check-for-label-stability)) measures whether the operator agrees with themself. Run `tools/self_agreement.py` on the export before interpreting AI kappa: unstable human labels cap any agreement the model can show.

## Rules

- Do **not** auto-refit the ordinal bins from a calibration report. Change one contrast or one cutoff at a time and compare weighted kappa on new held-out batches.
- Do **not** turn `face >= t` into a dataset gate. The dataset builder gates on explicit human `像/不像` decisions and optional star floors; AI-based gates are excluded by design.
- Keep the calibration export and its schema version together. Schema 3 adds the `artifacts` dimension; do not compare kappas across schema versions as if they were the same task.
- Check `coverage` in the project or export before calibrating: a dimension with zero evidence rows cannot produce pairs. The desk shows how many of the samples actually have evidence (`AI 证据 n/总`). Body dimensions currently have no automatic evidence at all.
- If the report says there are no star pairs, the honest conclusion is that human phase has not started yet — not that the model is uncalibrated in a fixable way.

See [evaluation](evaluation.md) for the scale definition and [dataset](dataset.md) for the gate that actually decides training inclusion.
