from __future__ import annotations

from pathlib import Path
from typing import List, Optional


def collect_pdf_paths(drawings_dir: Path) -> List[Path]:
    pdfs = sorted(drawings_dir.glob("*.pdf")) + sorted(drawings_dir.glob("*.PDF"))
    # De-duplicate if both glob patterns overlap unexpectedly.
    unique = []
    seen = set()
    for p in pdfs:
        key = p.resolve()
        if key in seen:
            continue
        seen.add(key)
        unique.append(p)
    return unique


def parse_page_filter(pages_arg: Optional[str]) -> Optional[set[int]]:
    if not pages_arg:
        return None

    pages: set[int] = set()
    chunks = [chunk.strip() for chunk in pages_arg.split(",") if chunk.strip()]
    if not chunks:
        raise ValueError("empty --pages value")

    for chunk in chunks:
        if "-" in chunk:
            start_raw, end_raw = chunk.split("-", 1)
            if not start_raw.strip().isdigit() or not end_raw.strip().isdigit():
                raise ValueError(f"invalid page range: {chunk}")
            start = int(start_raw.strip())
            end = int(end_raw.strip())
            if start <= 0 or end <= 0:
                raise ValueError(f"page numbers must be >= 1: {chunk}")
            if start > end:
                start, end = end, start
            pages.update(range(start, end + 1))
            continue

        if not chunk.isdigit():
            raise ValueError(f"invalid page token: {chunk}")
        page = int(chunk)
        if page <= 0:
            raise ValueError(f"page numbers must be >= 1: {chunk}")
        pages.add(page)

    return pages
