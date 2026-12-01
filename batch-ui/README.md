# Batch workspace

The Python server serves the optional workspace at `/batches` using the checked-in files in `web/batches/`. It reads the active project from `/api/project` and requests previews from `/thumb/<id>/output`. Shared controls, theme, motion tokens and icons come from the desk's `/ui.css`, `/ui.js` and `/icons.svg`.

## Rebuild

Run the following from `batch-ui/` with Node 22 or newer and npm.

```sh
npm ci
npm run build
```

The build type-checks the TSX source, bundles the application with esbuild, generates the used Tailwind utilities and writes `assets/workspace.js`, `assets/workspace.css` and `THIRD-PARTY.txt` next to `web/batches/index.html`. Sonner's published stylesheet is included at build time to respect the server's content security policy.

## Data and navigation

Groups use the manifest's `batch` field across roles. Missing and empty batch names share the `''` key. A batch name is the group identity for sorting: use stable, distinct names across imports. Renaming one makes it a new group, and reusing a name reuses that group's saved position. The list starts in first-appearance order. Explicit moves save the ordered names to `review-batch-order:<project_key>` in local storage. Unlisted names follow in original order. Restoring import order removes the key, allowing the desk to reproduce the original item sequence. Undo keeps its previous and resulting orders in session storage, validates the current saved order and survives a reload in the same tab.

The report follows the same preference-first rule as the review desk, then falls back to legacy likeness decisions when no five-level preference exists. Levels 1–2 indicate “像”, 3 indicates “已标待定” and 4–5 indicate “不像”. The data table exposes the counts and percentages. Selecting a batch leaves the desk cursor intact. Each preview links to its own `/?item=<id>`, and the return link restores the entry sample.

The Embla gallery mounts up to 12 cards from the selected batch and paginates the rest. On touch screens the strip supports horizontal swipes. Sorting supports a pointer handle, a keyboard handle and move buttons. The batch finder becomes available at eight groups.

## Component sources

The Button adapts the registry's `asChild` Radix Slot and CVA variants to the shared control tokens. Radix primitives supply the tabs, tooltip and finder dialog. [shadcn/ui Button registry](https://ui.shadcn.com/r/styles/new-york-v4/button.json)

The drag indicator adapts Magic UI's masked border and Motion offset path to a single pass on pickup. Reduced motion uses a static outline. [Magic UI Border Beam registry source](https://github.com/magicuidesign/magicui/blob/main/apps/www/registry/magicui/border-beam.tsx)

The rebuild collects distributed dependency licenses and notices from the bundles' inputs. `licenses/` includes the registry component licenses and upstream license texts omitted by some npm distributions. [Bundled third-party notices](../web/batches/THIRD-PARTY.txt)

## Verify

With Playwright, a Chromium executable and Pillow available, run `python check_browser.py`. It starts a disposable Python server, exercises the desk entry, both drag sensors, local order and undo, the report, finder, touch swipe and sample deep links. Pass `--axe /path/to/axe.min.js` for WCAG A/AA checks and `--screenshots /path/to/output` for desktop and phone captures. The script prints selection-to-next-frame timings on a 613-sample fixture. From a development machine using the repository's browser test environment, run this command from `batch-ui/`.

```sh
uv run --no-project --with playwright --with pillow python check_browser.py
uv run --no-project --with playwright --with pillow python check_rating.py
```
