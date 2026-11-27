# Album review and training-set preparation

The album desk turns a real photo library into a reviewed reference set. It runs beside the generation review UI and uses the same local project directory.

## Start

```sh
python -m pip install Pillow opencv-python onnxruntime numpy
python app.py --project .local/review \
  --album-root /path/to/photo-libraries \
  --album-model /path/to/det_10g.onnx
```

Open [http://127.0.0.1:8765/albums](http://127.0.0.1:8765/albums). Only directories under `--album-root` are readable; repeat the flag to authorize several roots. `--album-model` is a local SCRFD 10G ONNX face detector. The scan refuses to start until both are supplied.

## Workflow

1. Choose a library root and descend to a folder. The library name is derived from the path, so re-scanning the same folder resumes the same index.
2. Start the scan. Status persists in `albums.sqlite3`: discovery, per-photo face detection, square-crop computation, then ready. An interrupted service marks the job as interrupted and the scan can be restarted. Re-scans only reprocess files whose modification time or size changed.
3. Each album opens one page of twelve items. Every item shows a square chest-and-above crop beside the full image. Leave a side unselected, select only the crop, select only the original, or select both.
4. Cards with no usable face, multiple faces, a clipped head, low sharpness, or anomalous landmarks are folded by default. Expand the folded section, or move any card between the two sections, to override the automatic decision. Notes and fold reasons are stored per photo.
5. Adjust the crop with the four-sided editor. The default crop is a square sized to twice the face width and positioned with head room above the brow. Edited coordinates stay in original-image space.
6. Export builds `training-exports/dataset-<job>/` with `crop/` (square PNG), `original/` (untouched copies), and `manifest.jsonl` recording source path, album, crop box, note and output paths. Export aborts if a source changed after the scan.

## Performance

The index is SQLite with WAL. Previews are generated on demand, cached in a bounded in-memory LRU, and served as small JPEGs; the original full frame is only requested when the comparison slot is visible. Only the active album page is fetched, images use lazy loading and `content-visibility`, and the folded section is not queried until expanded. The scan processes bounded batches so status updates and browsing stay responsive on large libraries.

## Extend with your own checks

The detector returns a face box and five landmarks; `albums.inspect` turns them into a reason code. Add checks there (for example duplicate detection, identity clustering, or adult-content classifiers) and a matching label in `albums.REASONS`. Keep rejection reasons visible and reversible so an automated decision never silently removes a photo.

Selected originals are also useful as body or composition references for generation. Full-body originals chosen here can be fed to the generation workflow; see [preference](preference.md) and [evaluation](evaluation.md) for the feedback loop.
