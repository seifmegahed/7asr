from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Dict, List, Tuple

COLUMNS = [
    "#",
    "Test Pack",
    "Page No.",
    "Is Image Page",
    "Line No.",
    "ISO No.",
    "Subline",
    "REV.",
    "SHEET",
    "Insulation Type",
    "INS THK",
    "Item",
    "DSC",
    "Diameter",
    "QTY",
    "Item No.",
]

GAP_REPORT_COLUMNS = [
    "Test Pack",
    "Page No.",
    "Is Image Page",
    "Line No.",
    "ISO No.",
    "SHEET",
    "Observed Item Nos",
    "Missing Item Nos",
    "Min Item No.",
    "Max Item No.",
    "Row Count",
]

ITEM_TOKEN_RE = re.compile(r"^\d{1,3}$")


def escape_md_cell(text: str) -> str:
    return text.replace("|", r"\|")


def write_csv(rows: List[Dict[str, str]], out_path: Path) -> None:
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in COLUMNS})


def write_markdown(rows: List[Dict[str, str]], out_path: Path) -> None:
    with out_path.open("w", encoding="utf-8") as f:
        f.write("| " + " | ".join(COLUMNS) + " |\n")
        f.write("| " + " | ".join(["---"] * len(COLUMNS)) + " |\n")
        for row in rows:
            values = [escape_md_cell(str(row.get(col, ""))) for col in COLUMNS]
            f.write("| " + " | ".join(values) + " |\n")


def build_gap_report(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    grouped: Dict[Tuple[str, str, str, str, str, str], List[int]] = {}
    for row in rows:
        item_token = (row.get("Item No.") or "").strip()
        if not ITEM_TOKEN_RE.fullmatch(item_token):
            continue
        key = (
            row.get("Test Pack", ""),
            row.get("Page No.", ""),
            row.get("Is Image Page", ""),
            row.get("Line No.", ""),
            row.get("ISO No.", ""),
            row.get("SHEET", ""),
        )
        grouped.setdefault(key, []).append(int(item_token))

    report_rows: List[Dict[str, str]] = []
    for key, nums in grouped.items():
        uniq = sorted(set(nums))
        if len(uniq) < 2:
            continue
        min_item, max_item = uniq[0], uniq[-1]
        expected = set(range(min_item, max_item + 1))
        missing = sorted(expected - set(uniq))
        if not missing:
            continue
        test_pack, page_no, is_image, line_no, iso_no, sheet = key
        report_rows.append(
            {
                "Test Pack": test_pack,
                "Page No.": page_no,
                "Is Image Page": is_image,
                "Line No.": line_no,
                "ISO No.": iso_no,
                "SHEET": sheet,
                "Observed Item Nos": ",".join(str(n) for n in uniq),
                "Missing Item Nos": ",".join(str(n) for n in missing),
                "Min Item No.": str(min_item),
                "Max Item No.": str(max_item),
                "Row Count": str(len(nums)),
            }
        )

    report_rows.sort(key=lambda r: (r["Test Pack"], int(r["Page No."] or "0"), r["SHEET"]))
    return report_rows


def write_gap_report(rows: List[Dict[str, str]], out_path: Path) -> None:
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=GAP_REPORT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in GAP_REPORT_COLUMNS})
