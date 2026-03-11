# 7asr

`7asr` parses piping drawing PDFs, extracts BOM rows, maps insulation data, classifies items using a keyword config, and exports:

- CSV table
- Markdown table
- Item-number gap report (for QA/manual review)

## Requirements

- Python 3
- `gs` (Ghostscript)
- `tesseract`

Optional for local ML hybrid pipeline:

- `paddleocr`
- `paddlepaddle`
- `paddlex[ocr]` (required for PaddleOCR 3.x `PPStructureV3`)

Check tools:

```bash
python3 --version
gs --version
tesseract --version
```

Install optional local ML backend:

```bash
pip install paddleocr paddlepaddle "paddlex[ocr]"
```

## Input

- Put drawing PDFs in `drawings/`.
- Configure item classes in `item_class_config.json`.

## Usage

No-args quickstart (writes into `bom_outputs/bom_YYYYMMDD_HHMMSS/`):

```bash
python3 7asr.py
```

Explicit paths:

```bash
python3 7asr.py \
  --drawings-dir drawings \
  --config item_class_config.json \
  --out-csv bom_output.csv \
  --out-md bom_output.md \
  --gap-report bom_item_gaps.csv
```

### Optional flags

- `--keep-tmp`: keep intermediate OCR/text files.
- `--no-progress`: disable progress bar output.
- `--pages`: process only selected page numbers, e.g.:
  - `--pages 61`
  - `--pages 4,61-62`
- `--skip-image-pages`: skip pages detected as image-only (text-layer-empty pages).
  - In this mode, OCR fallback is disabled to keep the run text-only.
- `--pipeline`: extraction mode.
  - `classic` (default): current regex/OCR heuristic pipeline.
  - `hybrid-ml`: local OSS table-structure extraction (PaddleOCR PP-Structure) + rule-based normalization.
    - Automatically falls back to a lighter table-structure backend when full PPStructureV3 is not compatible.
- `--ml-lang`: language code for local ML backend (default: `en`).
- `--out-dir`: output directory for generated files.
  - If no output paths are provided, the script creates `bom_outputs/bom_<timestamp>/` automatically.
  - Explicit `--out-csv` / `--out-md` / `--gap-report` override `--out-dir` for those files.

Hybrid local ML run example:

```bash
python3 7asr.py --pipeline hybrid-ml
```

If `hybrid-ml` fails at backend init, check:

- You installed into the same interpreter you run (`python3 -m pip ...`).
- For PaddleOCR 3.x, install extras: `python3 -m pip install "paddlex[ocr]"`.
- If you hit `cannot import name 'fused_rms_norm_ext'`, your Paddle/PaddleX stack is incompatible for full PPStructureV3 modules.
  - The extractor now tries a table-only/fallback backend automatically.
  - If it still fails, upgrade PaddlePaddle to a newer 3.x build and reinstall `paddlex[ocr]`.
- If offline, point PaddleOCR/PaddleX to pre-downloaded local model dirs.

## Tests

Run unit tests:

```bash
python3 -m unittest discover -s tests -v
```

## Outputs

### 1) Main BOM output (`bom_output.csv`, `bom_output.md`)

Columns:

1. `#`
2. `Test Pack`
3. `Page No.`
4. `Is Image Page`
5. `Line No.`
6. `ISO No.`
7. `Subline`
8. `REV.`
9. `SHEET`
10. `Insulation Type`
11. `INS THK`
12. `Item`
13. `DSC`
14. `Diameter`
15. `QTY`
16. `Item No.`

Notes:

- `Test Pack` = source PDF filename (without extension).
- `Diameter` normalization:
  - `10X2` -> `10`
  - `6x4` -> `6`
  - fractions like `3/4` -> `0.75`
- `Item` can be blank when no keyword match is found.
- `Is Image Page=true` helps filter rows that likely need manual verification.

### 2) Gap report (`bom_item_gaps.csv`)

This report highlights missing `Item No.` values within each page group.  
Use it to quickly identify likely OCR misses.

## Classification config

Current file uses:

```json
{
  "classes": {
    "PIPE": ["pipe", "pipes"],
    "ELB": ["elb", "elbow"],
    "45 ELB": ["45° elb", "45 elb", "45 deg elb", "45 degree elbow", "45 elbow", "elbow 45"]
  }
}
```

Supported config shapes:

- `{"classes": {"ITEM": ["kw1", "kw2"]}}`
- `{"item_classes": [{"item": "ITEM", "keywords": ["kw1"]}]}`
- `{"ITEM": ["kw1", "kw2"]}`

Matching behavior:

- Case-insensitive substring matching.
- If multiple keywords match, the most specific (longest keyword) wins.

## Temp files and cleanup

- The script writes intermediates to `.tmp/` (project root).
- Per-PDF temp folders are auto-deleted after processing.
- If `.tmp/` becomes empty, it is removed.
- With `--keep-tmp`, temp folders are preserved.

## Known limitations

- Some fully image-based pages may still miss rows or metadata due to OCR quality.
- Non-image pages are parsed from extracted text first; OCR is used as fallback when text parsing yields no rows.
- Use both:
  - `Is Image Page=true` filter
  - `bom_item_gaps.csv`
  for manual review prioritization.
