#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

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

DEFAULT_COLUMN_RATIOS = {
    "desc": 0.694,   # DESCRIPTION column on 7017px-wide sample pages.
    "diam": 0.942,   # DIAMETER column.
    "qty": 0.971,    # QTY column.
}

ITEM_TOKEN_RE = re.compile(r"^\d{1,3}$")
QTY_TOKEN_RE = re.compile(r"^\d[\d,\.]*$")
OCR_TEXT_ROW_RE = re.compile(
    r"(?P<body>[A-Za-z0-9\-\°\"'\(\)\.,:/\+_\s\[\]\|]+?)\s+"
    r"(?P<diam>\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?)\s+"
    r"(?P<qty>\d[\d,\.]*)\s*$"
)
INS_RE = re.compile(
    r"(?<!\d)(\d+(?:\.\d+)?)\s+([A-Z])\s+((?:\d\s*){1,3})\s+L\s*P\s*S\s*\d"
)
INS_SPEC_LINE_RE = re.compile(
    r"\b\d+\s+(?P<ins>[A-Z])\s+(?P<dia>\d+(?:\.\d+)?)\s+[A-Z]\s+(?P<thk>\d{1,3})\b"
)
ISO_BLOCK_RE = re.compile(
    r"\bISO\s+([A-Z]{3})\s+([A-Z0-9]{4})\s+(\d{6})\s+(\d{4})\s+(\d{2})\s+(\d{2})\b"
)
TEXT_BOM_ROW_RE = re.compile(
    r"(?:^|\s{2,})(?P<item>\d{1,3})\s+(?P<body>.+?)\s+"
    r"(?P<diam>\d+(?:\.\d+)?(?:/\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?(?:/\d+)?)?)\s+"
    r"(?P<qty>\d[\d,\.]*)\s*$"
)


def print_progress(current: int, total: int, prefix: str = "") -> None:
    total = max(total, 1)
    current = max(0, min(current, total))
    width = 30
    ratio = current / total
    filled = int(width * ratio)
    bar = "#" * filled + "-" * (width - filled)
    message = f"{prefix}[{bar}] {current}/{total} ({ratio * 100:5.1f}%)"
    if sys.stdout.isatty():
        print(f"\r{message}", end="", flush=True)
        if current >= total:
            print()
    else:
        # Non-interactive fallback: print only milestone updates.
        if current in {1, total} or current % max(1, total // 10) == 0:
            print(message, flush=True)


def run_checked(
    cmd: Sequence[str],
    capture_text: bool = False,
    progress_label: str = "",
) -> str:
    try:
        if capture_text:
            return subprocess.check_output(
                cmd,
                text=True,
                stderr=subprocess.DEVNULL,
            )
        if progress_label:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            spinner = "|/-\\"
            tick = 0
            while True:
                rc = proc.poll()
                if rc is not None:
                    if rc != 0:
                        raise subprocess.CalledProcessError(rc, cmd)
                    if sys.stdout.isatty():
                        print(f"\r{progress_label} done.", flush=True)
                    else:
                        print(f"{progress_label} done.", flush=True)
                    return ""

                if sys.stdout.isatty():
                    ch = spinner[tick % len(spinner)]
                    print(f"\r{progress_label} {ch}", end="", flush=True)
                elif tick % 20 == 0:
                    print(f"{progress_label} ...", flush=True)
                tick += 1
                time.sleep(0.1)
        else:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ""
    except FileNotFoundError as exc:
        raise RuntimeError(f"Required command not found: {cmd[0]}") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}), exit={exc.returncode}") from exc


def load_classifier(config_path: Path) -> List[Tuple[str, List[str]]]:
    if not config_path.exists():
        return []
    with config_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    pairs: List[Tuple[str, List[str]]] = []
    if isinstance(data, dict) and isinstance(data.get("classes"), dict):
        for item, keywords in data["classes"].items():
            if isinstance(keywords, list):
                pairs.append((str(item), [str(k).lower() for k in keywords if str(k).strip()]))
    elif isinstance(data, dict) and isinstance(data.get("item_classes"), list):
        for entry in data["item_classes"]:
            if not isinstance(entry, dict):
                continue
            item = entry.get("item")
            keywords = entry.get("keywords")
            if item and isinstance(keywords, list):
                pairs.append((str(item), [str(k).lower() for k in keywords if str(k).strip()]))
    elif isinstance(data, dict):
        for item, keywords in data.items():
            if isinstance(keywords, list):
                pairs.append((str(item), [str(k).lower() for k in keywords if str(k).strip()]))
    return pairs


def classify_item(desc: str, classifier: List[Tuple[str, List[str]]]) -> str:
    text = desc.lower()
    best_item = ""
    best_score = -1
    best_order = 10**9

    for order, (item, keywords) in enumerate(classifier):
        for keyword in keywords:
            if not keyword:
                continue
            if keyword in text:
                # Prefer more specific matches (longer keywords), then config order.
                score = len(keyword)
                if score > best_score or (score == best_score and order < best_order):
                    best_item = item
                    best_score = score
                    best_order = order

    return best_item


def normalize_ws(text: str) -> str:
    text = text.replace("\x00", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_int(token: str) -> Optional[int]:
    return int(token) if ITEM_TOKEN_RE.fullmatch(token) else None


def parse_diameter_token(token: str) -> Optional[str]:
    cleaned = (
        token.replace("—", "-")
        .replace("–", "-")
        .replace("“", "")
        .replace("”", "")
        .replace('"', "")
        .replace("'", "")
        .strip()
        .strip(",;|")
    )
    cleaned = cleaned.replace(" ", "")
    cleaned = cleaned.upper()
    if not cleaned:
        return None

    if "X" in cleaned:
        cleaned = cleaned.split("X", 1)[0]

    if re.fullmatch(r"\d+/\d+", cleaned):
        num, den = cleaned.split("/", 1)
        den_val = float(den)
        if den_val == 0:
            return None
        val = float(num) / den_val
        out = f"{val:.6f}".rstrip("0").rstrip(".")
        return out

    if re.fullmatch(r"\d+(?:\.\d+)?", cleaned):
        return cleaned.rstrip("0").rstrip(".") if "." in cleaned else cleaned
    return None


def normalize_output_diameter(raw_token: str) -> str:
    parsed = parse_diameter_token(raw_token)
    return parsed if parsed is not None else normalize_ws(raw_token)


def parse_footer_metadata(flat: str) -> Optional[Dict[str, str]]:
    matches = list(ISO_BLOCK_RE.finditer(flat))
    if not matches:
        return None
    # Last match is typically the active footer table on the sheet.
    m = matches[-1]
    service, unit, seq, subline, sheet, total = m.groups()
    core = f"{unit}{seq}"

    line_pat = rf'\b\d+(?:\.\d+)?"-[A-Z]{{3}}-{core}-[A-Z0-9]+(?:-[A-Z0-9]+)?\b'
    line_candidates = list(dict.fromkeys(re.findall(line_pat, flat)))
    line_no = line_candidates[0] if line_candidates else ""

    iso_pat = rf"\b[A-Z0-9]+-{service}-{core}\b"
    iso_candidates = list(dict.fromkeys(re.findall(iso_pat, flat)))
    iso_no = ""
    for cand in iso_candidates:
        if re.match(rf"^{unit}A\d{{2}}-{service}-{core}$", cand):
            iso_no = cand
            break
    if not iso_no and iso_candidates:
        iso_no = iso_candidates[0]

    sheet_out = f"{int(sheet)}-{int(total)}"
    # REV can be noisy in OCR order; most drawings are numeric revisions.
    rev = "0"
    tail = flat[m.end() : m.end() + 220]
    rev_digits = re.findall(r"\b(\d)\b", tail)
    if rev_digits:
        rev = rev_digits[0]

    return {
        "line_no": line_no,
        "iso_no": iso_no,
        "subline": subline,
        "sheet": sheet_out,
        "rev": rev,
        "service": service,
        "core": core,
    }


def parse_line_main_diameter(line_no: str) -> Optional[str]:
    m = re.search(r'(\d+(?:\.\d+)?)"', line_no)
    if m:
        return normalize_output_diameter(m.group(1))
    m = re.search(r"\b(\d+(?:\.\d+)?)-[A-Z]{3}-", line_no)
    if m:
        return normalize_output_diameter(m.group(1))
    return None


def parse_insulation_map(text: str) -> List[Tuple[str, str, str]]:
    # Returns ordered entries as (diameter_norm, ins_type, ins_thk).
    entries: List[Tuple[str, str, str]] = []
    seen = set()

    flat = normalize_ws(text)
    for m in INS_RE.finditer(flat):
        dia = normalize_output_diameter(m.group(1))
        ins_type = m.group(2).strip()
        thk = "".join(ch for ch in m.group(3) if ch.isdigit())
        if dia and ins_type and thk:
            key = (dia, ins_type, thk)
            if key in seen:
                continue
            seen.add(key)
            entries.append((dia, ins_type, thk))

    # Newer sheets often keep insulation in the piping-spec row, e.g. "... 5 H 4 H 50".
    for raw_line in text.splitlines():
        line = normalize_ws(raw_line)
        if "-PID-" not in line:
            continue
        for m in INS_SPEC_LINE_RE.finditer(line):
            dia = normalize_output_diameter(m.group("dia"))
            ins_type = m.group("ins").strip()
            thk = m.group("thk").strip()
            if dia and ins_type and thk:
                key = (dia, ins_type, thk)
                if key in seen:
                    continue
                seen.add(key)
                entries.append((dia, ins_type, thk))
    return entries


def parse_bom_rows_from_text(raw_text: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    seen = set()

    raw_lines = raw_text.splitlines()
    marker_idx: Optional[int] = None
    for i, raw in enumerate(raw_lines):
        line_u = normalize_ws(raw).upper()
        if "POS DESCRIPTION" in line_u or "BILL OF MATERIAL" in line_u or "BILLOFMATERIAL" in line_u:
            marker_idx = i
            break

    if marker_idx is not None:
        candidate_lines = raw_lines[marker_idx : min(len(raw_lines), marker_idx + 350)]
    else:
        candidate_lines = raw_lines

    for raw_line in candidate_lines:
        line_raw = raw_line.replace("\x00", " ").rstrip()
        if not line_raw.strip():
            continue
        if not re.search(r"\d", line_raw):
            continue
        if not re.search(r"\s\d[\d,\.]*\s*$", line_raw):
            continue
        # gs txtwrite lines can be very wide due coordinate dumps; parse only the tail.
        line_tail = line_raw[-800:]
        m = TEXT_BOM_ROW_RE.search(line_tail)
        if not m:
            continue

        item_no = parse_int(m.group("item"))
        if item_no is None or item_no <= 0 or item_no > 300:
            continue

        body = normalize_ws(m.group("body"))
        if not re.search(r"[A-Za-z]", body):
            continue
        if item_no > 20:
            body_tokens = body.split()
            for i, tok in enumerate(body_tokens[:10]):
                maybe = parse_int(tok.strip('",;:()[]{}'))
                if maybe is None or maybe <= 0 or maybe > 300:
                    continue
                if i + 1 >= len(body_tokens):
                    continue
                nxt = body_tokens[i + 1]
                if re.search(r"[A-Za-z]", nxt) or "-" in nxt:
                    item_no = maybe
                    break

        upper = body.upper()
        if any(
            noise in upper
            for noise in (
                "POS DESCRIPTION",
                "BILL OF MATERIAL",
                "LINE NO",
                "ISOMETRIC",
            )
        ):
            continue
        if (
            "," not in body
            and "SUPPORT" not in upper
            and not re.search(r"\b[A-Z0-9]+-[A-Z0-9]+-[A-Z0-9]+\b", upper)
        ):
            continue

        dsc = normalize_ws(body.split(",", 1)[0])
        dsc = re.sub(r"^(CONT\.?\s+ON\s+)+", "", dsc, flags=re.IGNORECASE)
        dsc = re.sub(r"^[^A-Za-z0-9]+", "", dsc)
        if not dsc:
            continue

        diameter = normalize_output_diameter(m.group("diam"))
        qty = m.group("qty").strip()
        key = (str(item_no), dsc, diameter, qty)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "Item No.": str(item_no),
                "DSC": dsc,
                "Diameter": diameter,
                "QTY": qty,
            }
        )

    return rows


def build_insulation_lookup(
    insulation_entries: List[Tuple[str, str, str]],
    line_no: str,
) -> Tuple[Dict[str, Tuple[str, str]], Tuple[str, str]]:
    dia_to_pair: Dict[str, Tuple[str, str]] = {}
    for dia, ins_type, thk in insulation_entries:
        # Keep latest value for a repeated diameter (more reliable on noisy overlays).
        dia_to_pair[dia] = (ins_type, thk)

    default_pair = ("", "")
    main_dia = parse_line_main_diameter(line_no)
    if main_dia and main_dia in dia_to_pair:
        default_pair = dia_to_pair[main_dia]
    elif insulation_entries:
        _, ins_type, thk = insulation_entries[-1]
        default_pair = (ins_type, thk)
    return dia_to_pair, default_pair


def lookup_insulation(
    item_diameter: str,
    dia_to_pair: Dict[str, Tuple[str, str]],
    default_pair: Tuple[str, str],
) -> Tuple[str, str]:
    if item_diameter in dia_to_pair:
        return dia_to_pair[item_diameter]
    return default_pair


def get_page_column_positions(words: List[Dict[str, int]]) -> Tuple[int, int, int, int, int]:
    page_width = max((w["right"] for w in words), default=7017)
    page_height = max((w["bottom"] for w in words), default=4963)

    desc_words = [w for w in words if w["text"].upper() == "DESCRIPTION" and w["top"] < 1500]
    diam_words = [w for w in words if w["text"].upper() == "DIAMETER" and w["top"] < 1500]
    qty_words = [w for w in words if w["text"].upper() == "QTY" and w["top"] < 1500]

    if desc_words and diam_words and qty_words:
        desc_word = min(desc_words, key=lambda w: w["top"])
        diam_word = min(diam_words, key=lambda w: abs(w["top"] - desc_word["top"]))
        qty_word = min(qty_words, key=lambda w: abs(w["top"] - desc_word["top"]))
        header_top = desc_word["top"]
        return desc_word["left"], diam_word["left"], qty_word["left"], header_top, page_height

    desc_x = int(page_width * DEFAULT_COLUMN_RATIOS["desc"])
    diam_x = int(page_width * DEFAULT_COLUMN_RATIOS["diam"])
    qty_x = int(page_width * DEFAULT_COLUMN_RATIOS["qty"])
    header_top = min((w["top"] for w in words), default=0) + 150
    return desc_x, diam_x, qty_x, header_top, page_height


def parse_tesseract_words(tsv_text: str) -> List[Dict[str, int]]:
    words: List[Dict[str, int]] = []
    reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t")
    for row in reader:
        if row.get("level") != "5":
            continue
        text = (row.get("text") or "").strip()
        if not text:
            continue
        try:
            left = int(row.get("left", 0))
            top = int(row.get("top", 0))
            width = int(row.get("width", 0))
            height = int(row.get("height", 0))
            block = int(row.get("block_num", 0))
            par = int(row.get("par_num", 0))
            line = int(row.get("line_num", 0))
        except ValueError:
            continue
        words.append(
            {
                "text": text,
                "left": left,
                "right": left + width,
                "top": top,
                "bottom": top + height,
                "block": block,
                "par": par,
                "line": line,
            }
        )
    return words


def extract_bom_rows_from_words(words: List[Dict[str, int]]) -> List[Dict[str, str]]:
    if not words:
        return []

    desc_x, diam_x, qty_x, header_top, page_height = get_page_column_positions(words)
    max_table_top = header_top + int(page_height * 0.60)

    grouped: Dict[Tuple[int, int, int], List[Dict[str, int]]] = {}
    for word in words:
        key = (word["block"], word["par"], word["line"])
        grouped.setdefault(key, []).append(word)

    parsed_rows: List[Tuple[int, int, Dict[str, str]]] = []
    for line_words in grouped.values():
        line_words = sorted(line_words, key=lambda w: w["left"])
        top = line_words[0]["top"]
        if top <= header_top + 20 or top > max_table_top:
            continue

        item_candidates = []
        for w in line_words:
            if not (desc_x - 250 <= w["left"] <= desc_x + 140):
                continue
            item_no = parse_int(w["text"])
            if item_no is None or item_no <= 0 or item_no > 300:
                continue
            item_candidates.append((item_no, w))
        if not item_candidates:
            continue
        item_no, item_word = min(item_candidates, key=lambda p: p[1]["left"])

        diam_candidates = []
        for w in line_words:
            if not (diam_x - 250 <= w["left"] <= qty_x - 20):
                continue
            dia = parse_diameter_token(w["text"])
            if dia is None:
                continue
            diam_candidates.append((dia, w))
        if not diam_candidates:
            continue
        diameter = diam_candidates[-1][0]

        qty_candidates = []
        for w in line_words:
            if w["left"] < qty_x - 150:
                continue
            token = w["text"].strip().strip(",;|")
            if QTY_TOKEN_RE.fullmatch(token):
                qty_candidates.append(token)
        if not qty_candidates:
            continue
        qty = qty_candidates[-1]

        desc_tokens = [
            w["text"]
            for w in line_words
            if w["left"] > item_word["right"] + 8 and w["left"] < diam_x - 140
        ]
        if not desc_tokens:
            continue
        desc_full = normalize_ws(" ".join(desc_tokens))
        dsc = normalize_ws(desc_full.split(",", 1)[0])
        dsc = re.sub(r"^(CONT\.?\s+ON\s+)+", "", dsc, flags=re.IGNORECASE)
        dsc = re.sub(r"^[^A-Za-z0-9]+", "", dsc)
        if not dsc:
            continue

        parsed_rows.append(
            (
                top,
                item_no,
                {
                    "Item No.": str(item_no),
                    "DSC": dsc,
                    "Diameter": diameter,
                    "QTY": qty,
                },
            )
        )

    parsed_rows.sort(key=lambda x: (x[0], x[1]))
    deduped: List[Dict[str, str]] = []
    seen = set()
    for _, __, row in parsed_rows:
        key = (row["Item No."], row["DSC"], row["Diameter"], row["QTY"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def ocr_page_tsv(image_path: Path) -> List[Dict[str, str]]:
    # Backward-compatible wrapper.
    return ocr_page_rows(image_path=image_path, is_image_page=False)


def ocr_page_text_candidates(image_path: Path) -> List[str]:
    flats: List[str] = []
    for psm in ("6", "11"):
        raw = run_checked(
            ["tesseract", str(image_path), "stdout", "--psm", psm],
            capture_text=True,
        )
        flat = normalize_ws(raw)
        if flat:
            flats.append(flat)
    return flats


def parse_item_no_and_desc_from_body(body: str) -> Tuple[Optional[str], Optional[str]]:
    # Keep the first comma-separated description segment as DSC.
    prefix = body.split(",", 1)[0].strip()
    tokens = prefix.split()
    candidates: List[Tuple[int, int, str]] = []

    for i, token in enumerate(tokens):
        item_no = parse_int(token)
        if item_no is None or item_no <= 0 or item_no > 300:
            continue
        desc_tokens = tokens[i + 1 :]
        if not desc_tokens:
            continue
        if not re.search(r"[A-Za-z]", desc_tokens[0]):
            continue
        desc = " ".join(desc_tokens).strip(" -|")
        if not desc:
            continue
        score = len(desc)
        if re.match(r"^(CONT\.?|ON)$", desc_tokens[0], re.IGNORECASE):
            score -= 30
        candidates.append((score, item_no, desc))

    if not candidates:
        return None, None
    candidates.sort(key=lambda x: x[0], reverse=True)
    _, item_no, desc = candidates[0]
    return str(item_no), desc


def parse_bom_rows_from_ocr_text(raw_text: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    seen = set()
    for raw_line in raw_text.splitlines():
        line = normalize_ws(raw_line)
        if not line:
            continue
        upper = line.upper()
        if any(
            noise in upper
            for noise in (
                "BILL OF MATERIAL",
                "POS DESCRIPTION",
                "DIAMETER",
                "QTY",
                "LINE NO",
                "ISOMETRIC",
                "NOTES",
            )
        ):
            continue

        m = OCR_TEXT_ROW_RE.search(line)
        if not m:
            continue
        body = m.group("body")
        # Heuristic: keep lines that look like BOM entries.
        if "," not in body and "SUPPORT" not in body.upper():
            continue

        item_no, dsc = parse_item_no_and_desc_from_body(body)
        if not item_no or not dsc:
            continue

        diameter = normalize_output_diameter(m.group("diam").replace(" ", ""))
        qty = m.group("qty").strip()

        key = (item_no, dsc, diameter, qty)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "Item No.": item_no,
                "DSC": dsc,
                "Diameter": diameter,
                "QTY": qty,
            }
        )

    rows.sort(key=lambda r: int(r["Item No."]))
    return rows


def ocr_page_rows(image_path: Path, is_image_page: bool) -> List[Dict[str, str]]:
    if not is_image_page:
        # Fast path for normal text/vector pages.
        for psm in ("6", "11"):
            tsv = run_checked(
                ["tesseract", str(image_path), "stdout", "--psm", psm, "tsv"],
                capture_text=True,
            )
            words = parse_tesseract_words(tsv)
            rows = extract_bom_rows_from_words(words)
            if rows:
                return rows

        # Last-resort fallback.
        tsv = run_checked(
            ["tesseract", str(image_path), "stdout", "--psm", "4", "tsv"],
            capture_text=True,
        )
        return extract_bom_rows_from_words(parse_tesseract_words(tsv))

    # Image-page mode: evaluate multiple OCR strategies and keep the best result.
    best_rows: List[Dict[str, str]] = []
    for psm in ("4", "6"):
        tsv = run_checked(
            ["tesseract", str(image_path), "stdout", "--psm", psm, "tsv"],
            capture_text=True,
        )
        words = parse_tesseract_words(tsv)
        rows_tsv = extract_bom_rows_from_words(words)
        if len(rows_tsv) > len(best_rows):
            best_rows = rows_tsv

        raw = run_checked(
            ["tesseract", str(image_path), "stdout", "--psm", psm],
            capture_text=True,
        )
        rows_text = parse_bom_rows_from_ocr_text(raw)
        if len(rows_text) > len(best_rows):
            best_rows = rows_text

    if best_rows:
        return best_rows

    # Sparse-text fallback.
    tsv = run_checked(
        ["tesseract", str(image_path), "stdout", "--psm", "11", "tsv"],
        capture_text=True,
    )
    return extract_bom_rows_from_words(parse_tesseract_words(tsv))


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


def process_pdf(
    pdf_path: Path,
    classifier: List[Tuple[str, List[str]]],
    temp_root: Path,
    keep_tmp: bool,
    show_progress: bool,
    page_filter: Optional[set[int]],
    skip_image_pages: bool,
) -> List[Dict[str, str]]:
    test_pack = pdf_path.stem
    rows: List[Dict[str, str]] = []

    temp_root.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"bom_{test_pack}_", dir=temp_root))
    try:
        text_pattern = tmp_dir / "text-%03d.txt"
        selected_pages: List[Tuple[int, Path]] = []

        if page_filter:
            for page_no in sorted(page_filter):
                text_page = tmp_dir / f"text-{page_no:03d}.txt"
                try:
                    run_checked(
                        [
                            "gs",
                            "-q",
                            f"-dFirstPage={page_no}",
                            f"-dLastPage={page_no}",
                            "-sDEVICE=txtwrite",
                            "-o",
                            str(text_page),
                            str(pdf_path),
                        ]
                    )
                except RuntimeError:
                    # Skip invalid/unrenderable pages when debugging with --pages.
                    continue
                selected_pages.append((page_no, text_page))
        else:
            run_checked(
                ["gs", "-q", "-sDEVICE=txtwrite", "-o", str(text_pattern), str(pdf_path)],
                progress_label=f"[{pdf_path.name}] Rendering text pages",
            )

            text_pages = sorted(tmp_dir.glob("text-*.txt"))
            for text_page in text_pages:
                page_match = re.search(r"(\d+)", text_page.stem)
                if not page_match:
                    continue
                page_no = int(page_match.group(1))
                selected_pages.append((page_no, text_page))

        total_pages = len(selected_pages)
        print(f"[info]   parsing pages: {total_pages}")

        for idx, (page_no, text_page) in enumerate(selected_pages, start=1):
            image_page = tmp_dir / f"img-{page_no:03d}.png"
            if not text_page.exists():
                if show_progress:
                    print_progress(idx, total_pages, prefix=f"[{pdf_path.name}] ")
                continue

            raw_text = text_page.read_text(encoding="utf-8", errors="ignore")
            flat = normalize_ws(raw_text)
            is_image_page = len(flat) < 50

            if skip_image_pages and is_image_page:
                if show_progress:
                    print_progress(idx, total_pages, prefix=f"[{pdf_path.name}] ")
                continue

            bom_rows: List[Dict[str, str]] = []
            if not is_image_page:
                bom_rows = parse_bom_rows_from_text(raw_text)

            if not bom_rows:
                if skip_image_pages:
                    if show_progress:
                        print_progress(idx, total_pages, prefix=f"[{pdf_path.name}] ")
                    continue
                if not image_page.exists():
                    try:
                        run_checked(
                            [
                                "gs",
                                "-q",
                                f"-dFirstPage={page_no}",
                                f"-dLastPage={page_no}",
                                "-sDEVICE=pnggray",
                                "-r300",
                                "-o",
                                str(image_page),
                                str(pdf_path),
                            ]
                        )
                    except RuntimeError:
                        if show_progress:
                            print_progress(idx, total_pages, prefix=f"[{pdf_path.name}] ")
                        continue
                bom_rows = ocr_page_rows(image_path=image_page, is_image_page=is_image_page)
            if is_image_page and len(bom_rows) < 8:
                hi_image_page = tmp_dir / f"img-hi-{page_no:03d}.png"
                run_checked(
                    [
                        "gs",
                        "-q",
                        f"-dFirstPage={page_no}",
                        f"-dLastPage={page_no}",
                        "-sDEVICE=pnggray",
                        "-r450",
                        "-o",
                        str(hi_image_page),
                        str(pdf_path),
                    ]
                )
                hi_rows = ocr_page_rows(image_path=hi_image_page, is_image_page=True)
                if len(hi_rows) > len(bom_rows):
                    bom_rows = hi_rows
            if show_progress:
                print_progress(idx, total_pages, prefix=f"[{pdf_path.name}] ")
            if not bom_rows:
                continue

            meta = parse_footer_metadata(flat)
            insulation_entries = parse_insulation_map(raw_text)

            # Fallback for image-only pages: extract footer/insulation context from OCR text.
            if (meta is None or not insulation_entries) and not skip_image_pages:
                can_ocr_fallback = image_page.exists()
                if not can_ocr_fallback:
                    try:
                        run_checked(
                            [
                                "gs",
                                "-q",
                                f"-dFirstPage={page_no}",
                                f"-dLastPage={page_no}",
                                "-sDEVICE=pnggray",
                                "-r300",
                                "-o",
                                str(image_page),
                                str(pdf_path),
                            ]
                        )
                        can_ocr_fallback = image_page.exists()
                    except RuntimeError:
                        can_ocr_fallback = False
                if can_ocr_fallback:
                    for ocr_flat in ocr_page_text_candidates(image_page):
                        if meta is None:
                            meta = parse_footer_metadata(ocr_flat)
                        if not insulation_entries:
                            insulation_entries = parse_insulation_map(ocr_flat)
                        if meta is not None and insulation_entries:
                            break

            if meta is None:
                meta = {
                    "line_no": "",
                    "iso_no": "",
                    "subline": "",
                    "rev": "",
                    "sheet": "",
                }

            dia_to_pair, default_pair = build_insulation_lookup(insulation_entries, meta["line_no"])

            for bom in bom_rows:
                diameter = normalize_output_diameter(bom["Diameter"])
                ins_type, ins_thk = lookup_insulation(diameter, dia_to_pair, default_pair)
                dsc = bom["DSC"]
                item_class = classify_item(dsc, classifier)

                rows.append(
                    {
                        "Test Pack": test_pack,
                        "Line No.": meta["line_no"],
                        "ISO No.": meta["iso_no"],
                        "Subline": meta["subline"],
                        "REV.": meta["rev"],
                        "SHEET": meta["sheet"],
                        "Page No.": str(page_no),
                        "Is Image Page": "true" if is_image_page else "false",
                        "Insulation Type": ins_type,
                        "INS THK": ins_thk,
                        "Item": item_class,
                        "DSC": dsc,
                        "Diameter": diameter,
                        "QTY": bom["QTY"],
                        "Item No.": bom["Item No."],
                    }
                )
    finally:
        if keep_tmp:
            print(f"[info] Kept temp directory: {tmp_dir}")
        else:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return rows


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Extract BOM rows from PDF drawings using OCR, classify items via keyword config, "
            "and write CSV + Markdown table outputs."
        )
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
            "paths are provided, a timestamped folder is created under .bom_outputs/."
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

    has_explicit_output = any([args.out_csv, args.out_md, args.gap_report])
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    default_out_dir = (Path.cwd() / ".bom_outputs" / f"bom_{timestamp}").resolve()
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


if __name__ == "__main__":
    raise SystemExit(main())
