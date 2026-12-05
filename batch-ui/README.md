# Batch workspace

The Python server serves the batch workspace at `/batches` using the checked-in files in `web/batches/`. It reads a compact project view from `/api/project?view=batches` and requests previews from `/thumb/<id>/output`. Controls, theme, motion tokens and icons use the desk's `/ui.css`, `/ui.js` and `/icons.svg`.

## Rebuild

Run from `batch-ui/` with Node 22 or newer and npm.

```sh
npm ci
npm run build
```

The build type-checks the source and writes the JavaScript modules, stylesheet and third-party notices to `web/batches/`. The report loads the Recharts module when its chart tab opens. [Bundled third-party notices](../web/batches/THIRD-PARTY.txt)

## Data and navigation

Groups use the manifest's `batch` field across roles. Missing and empty names share the `''` key. Batch names identify groups for sorting. The list starts in first-appearance order, and moves save the ordered names to `review-batch-order:<project_key>` in local storage. Unlisted names follow in import order. Restoring import order removes the key and lets the desk reproduce the original item sequence. The last successful sort can be undone in the same tab, including after reload. A sort from another tab invalidates earlier undo and a drag in progress.

The report uses the desk's preference calculation. Levels 1–2 count as “像”, 3 as “已标待定” and 4–5 as “不像”. Samples in a blind review count under “待复核” until the new vote is saved. The data table opens automatically when all samples share a judgment category, and an explicit tab choice carries across batches.

The workspace opens the entry sample or desk cursor when available. Otherwise it prefers a batch with a pending recheck, then a batch with an unjudged sample. The Embla gallery keeps at most 12 previews per page and remembers each visited position for this session. Preview links open individual samples. The desk return link restores the original sample and same-tab filters. Returning to the workspace refreshes judgments and keeps the current preview position. If a refresh fails, the workspace keeps the previous data visible and offers a retry.

Sorting supports touch and pointer drag, keyboard drag and move buttons. Press Escape or Tab to cancel a keyboard drag. With focus in the order pane, use Ctrl+Z or Command+Z to undo. The finder becomes available at eight groups. Radix UI supplies the tabs and finder dialog, and the Button uses the shared styles and the registry's `asChild` composition. [shadcn/ui Button registry](https://ui.shadcn.com/r/styles/new-york-v4/button.json)

## Verify

The browser checks start a disposable server and exercise the desk round trip, sorting and undo invariants, chart and table switching, blind-review privacy, touch swipe, runtime motion preference, and recovery from failed requests. They print selection-to-next-frame timings on a 613-sample fixture. Add `--axe /path/to/axe.min.js` for WCAG A/AA checks or `--screenshots /path/to/output` for desktop and phone captures.

```sh
uv run --no-project --with playwright --with pillow python check_browser.py
uv run --no-project --with playwright --with pillow python check_rating.py
```
