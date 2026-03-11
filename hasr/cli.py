from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .core import (
    build_gap_report,
    collect_pdf_paths,
    ensure_ml_backend_available,
    load_classifier,
    parse_page_filter,
    process_pdf,
    write_csv,
    write_gap_report,
    write_markdown,
)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="7asr",
        description=(
            "7asr extracts BOM rows from PDF drawings using OCR/ML, classifies items "
            "via keyword config, and writes CSV + Markdown outputs."
        ),
    )
    parser.add_argument(
        "--drawings-dir",
        default="drawings",
        help="Folder that contains input drawing PDF files (default: drawings).",
    )
    parser.add_argument(
        "--config",
        default="item_class_config.json",
        help="JSON config file with item classes and keyword arrays.",
    )
    parser.add_argument(
        "--out-csv",
        default="",
        help="Optional explicit output CSV path.",
    )
    parser.add_argument(
        "--out-md",
        default="",
        help="Optional explicit output Markdown path.",
    )
    parser.add_argument(
        "--gap-report",
        default="",
        help="Optional explicit output CSV path for missing item-number gap report.",
    )
    parser.add_argument(
        "--out-dir",
        default="",
        help=(
            "Optional output directory for generated files. If omitted and no explicit output "
            "paths are provided, a timestamped folder is created under bom_outputs/."
        ),
    )
    parser.add_argument(
        "--keep-tmp",
        action="store_true",
        help="Keep temporary intermediate text/image files.",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable progress bar output.",
    )
    parser.add_argument(
        "--pages",
        default="",
        help="Optional page filter (e.g. '4', '4,61-62'). Applies to each PDF.",
    )
    parser.add_argument(
        "--skip-image-pages",
        action="store_true",
        help="Skip pages detected as image-only (no text layer).",
    )
    parser.add_argument(
        "--pipeline",
        default="classic",
        choices=["classic", "hybrid-ml"],
        help="Extraction pipeline: classic rules or hybrid local-ML table extraction.",
    )
    parser.add_argument(
        "--ml-lang",
        default="en",
        help="Language code for local ML table OCR backend (used by hybrid-ml).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    drawings_dir = Path(args.drawings_dir).resolve()
    config_path = Path(args.config).resolve()
    temp_root = Path.cwd() / ".tmp"
    try:
        page_filter = parse_page_filter(args.pages)
    except ValueError as exc:
        print(f"[error] invalid --pages: {exc}", file=sys.stderr)
        return 1

    if not drawings_dir.exists() or not drawings_dir.is_dir():
        print(f"[error] drawings directory not found: {drawings_dir}", file=sys.stderr)
        return 1

    pdf_paths = collect_pdf_paths(drawings_dir)
    if not pdf_paths:
        print(f"[error] no PDF files found in: {drawings_dir}", file=sys.stderr)
        return 1

    if args.pipeline == "hybrid-ml":
        try:
            ensure_ml_backend_available(args.ml_lang)
        except RuntimeError as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 1

    has_explicit_output = any([args.out_csv, args.out_md, args.gap_report])
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    default_out_dir = (Path.cwd() / "bom_outputs" / f"bom_{timestamp}").resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (default_out_dir if not has_explicit_output else None)

    def resolve_out_path(explicit: str, default_name: str) -> Path:
        if explicit:
            return Path(explicit).resolve()
        if out_dir is not None:
            return (out_dir / default_name).resolve()
        return Path(default_name).resolve()

    out_csv = resolve_out_path(args.out_csv, "bom_output.csv")
    out_md = resolve_out_path(args.out_md, "bom_output.md")
    gap_report_path = resolve_out_path(args.gap_report, "bom_item_gaps.csv")
    for p in (out_csv, out_md, gap_report_path):
        p.parent.mkdir(parents=True, exist_ok=True)

    classifier = load_classifier(config_path)
    all_rows: List[Dict[str, str]] = []

    for pdf in pdf_paths:
        print(f"[info] Processing {pdf.name} ...")
        try:
            rows = process_pdf(
                pdf_path=pdf,
                classifier=classifier,
                temp_root=temp_root,
                keep_tmp=args.keep_tmp,
                show_progress=not args.no_progress,
                page_filter=page_filter,
                skip_image_pages=args.skip_image_pages,
                pipeline=args.pipeline,
                ml_lang=args.ml_lang,
            )
            all_rows.extend(rows)
            print(f"[info]   extracted rows: {len(rows)}")
        except RuntimeError as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 1

    for idx, row in enumerate(all_rows, start=1):
        row["#"] = str(idx)

    write_csv(all_rows, out_csv)
    write_markdown(all_rows, out_md)
    gap_rows = build_gap_report(all_rows)
    write_gap_report(gap_rows, gap_report_path)

    if not args.keep_tmp and temp_root.exists() and temp_root.is_dir():
        try:
            next(temp_root.iterdir())
        except StopIteration:
            temp_root.rmdir()

    print(f"[done] Total rows: {len(all_rows)}")
    if out_dir is not None:
        print(f"[done] Output directory: {out_dir}")
    print(f"[done] CSV: {out_csv}")
    print(f"[done] MD : {out_md}")
    print(f"[done] Gap report: {gap_report_path} ({len(gap_rows)} gap group(s))")
    return 0
