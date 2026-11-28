# Project readiness report

One command shows what still blocks a trustworthy training set:

```sh
python tools/project_report.py .local/review --json .local/status.json
```

It reads `project.json`, `auto.json` and `reviews.sqlite3` directly (no server needed) and prints:

```text
项目 角色生成评审台：187 项，已判断 10，像 4，默认门槛通过 0（{'artifacts': 3}）
证据覆盖：face 证据 89（可评分 89），upper_body 证据 108（无星级建议），...，artifacts 证据 0（无星级建议）
批次进度：PoseWear 剧情姿势 判断 0/88，证据 88/88，同角度参考回归 判断 0/21，证据 21/21，...
校准配对：0（还不能校准 AI）
复核：0 行，翻转像/不像 0 项
注意：已批准样片里没有一条满足默认星级门槛（瑕疵 >= 3.0）
注意：没有自动证据的维度：artifacts
注意：没有「人工星级 + AI 证据」配对，校准和偏好方向尚不可用
```

## What each line means

| Line | Meaning | Action |
|---|---|---|
| `已判断 / 像` | Likeness decisions and yes-count | Review first; dataset gates need yes decisions |
| `默认门槛通过` | Items with `像` **and** every `min_scores` floor met (default `artifacts >= 3`) | Rate 技术瑕疵 in the dimension panel (`D`); the desk never invents an artifact score. AI-backed dimensions may already carry `系统` defaults |
| `证据覆盖` (`items/scored`) | Evidence rows vs rows that carry an integer suggestion | Zero evidence means the dimension is unassisted; zero scored means the score was deliberately withheld (expression) |
| `批次进度` | Judged/total per batch | Pick the largest unfinished batch |
| `校准配对` | Human star + AI evidence snapshots saved together; `系统` rows are excluded | Under `--min-pairs` the calibration report must stay `insufficient` |
| `系统默认分` | Ratings written by desk auto-fill (`reviewer=系统`), by dimension | Not human labels; use `generated.require_human` for a purely human gate |
| `五级偏好` | Counts of the one-key 1–5 preference labels | Use the raw five levels for ranking/calibration; the desk derives `likeness` and the level-2 aesthetic flag |
| `复核` | Blind re-check rows and likeness flips | A flip needs a third judgment or a clearer rubric before the item enters a dataset |
| `注意` | Blocking gaps | Each warning maps to a documented next step |

Customize the floor for the dataset you plan to build:

```sh
python tools/project_report.py .local/review --min-score artifacts=4 --min-score face=3
```

The report is advisory. The dataset builder is the authority: it re-reads the same database, applies the same gates (plus `require_stable` if enabled), hashes every copy and refuses to build when nothing passes. Run [calibration](calibration.md), [self-agreement](evaluation.md#blind-re-check-for-label-stability) and the [dataset verifier](dataset.md#verify-before-training) after the report stops warning.

## Exit behavior

The report always exits 0: it describes state, it does not publish. Use `--json` for a machine-readable summary in dashboards or cron checks, and compare `judged`, `gate.pass_gate` and `calibration_pairs` across runs to see whether a review pass actually moved the pipeline.
