from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ITEM_TOKEN_RE = re.compile(r"^\d{1,3}$")
QTY_TOKEN_RE = re.compile(r"^\d[\d,\.]*$")

_ML_ENGINE_CACHE: Dict[str, Any] = {}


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

class _HTMLTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: List[List[List[str]]] = []
        self._in_table = False
        self._in_row = False
        self._in_cell = False
        self._table: List[List[str]] = []
        self._row: List[str] = []
        self._cell_chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "table":
            self._in_table = True
            self._table = []
        elif self._in_table and t == "tr":
            self._in_row = True
            self._row = []
        elif self._in_row and t in ("td", "th"):
            self._in_cell = True
            self._cell_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._in_row and t in ("td", "th") and self._in_cell:
            self._in_cell = False
            self._row.append(normalize_ws("".join(self._cell_chunks)))
        elif self._in_table and t == "tr" and self._in_row:
            self._in_row = False
            if any(cell.strip() for cell in self._row):
                self._table.append(self._row)
        elif t == "table" and self._in_table:
            self._in_table = False
            if self._table:
                self.tables.append(self._table)


def parse_html_tables(html: str) -> List[List[List[str]]]:
    parser = _HTMLTableParser()
    parser.feed(html)
    return parser.tables


def _append_html_candidates(obj: Any, out: List[str], seen: Optional[set[int]] = None) -> None:
    if seen is None:
        seen = set()

    oid = id(obj)
    if oid in seen:
        return
    seen.add(oid)

    if obj is None:
        return

    if isinstance(obj, str):
        text = obj.strip()
        if "<table" in text.lower():
            out.append(text)
        return

    if isinstance(obj, dict):
        for value in obj.values():
            _append_html_candidates(value, out, seen)
        return

    if isinstance(obj, (list, tuple)):
        for value in obj:
            _append_html_candidates(value, out, seen)
        return

    # PaddleX result objects often expose structured exports as properties.
    for attr in ("html", "json", "str"):
        if hasattr(obj, attr):
            try:
                value = getattr(obj, attr)
            except Exception:
                continue
            _append_html_candidates(value, out, seen)


def _extract_table_matrices_from_ml_result(result: Any) -> List[List[List[str]]]:
    matrices: List[List[List[str]]] = []
    html_candidates: List[str] = []
    _append_html_candidates(result, html_candidates)
    for html in html_candidates:
        for table in parse_html_tables(html):
            if table:
                matrices.append(table)
    return matrices


def _build_table_structure_fallback(
    paddleocr_module: Any,
    ml_lang: str,
) -> Optional[Tuple[str, Any]]:
    if not hasattr(paddleocr_module, "TableStructureRecognition"):
        return None

    ts_cls = getattr(paddleocr_module, "TableStructureRecognition")
    ts_engine = None
    last_ts_exc: Optional[Exception] = None
    for ts_kwargs in (
        {"model_name": "SLANet_plus"},
        {"lang": ml_lang},
        {},
    ):
        try:
            ts_engine = ts_cls(**ts_kwargs)
            break
        except Exception as ts_exc:
            last_ts_exc = ts_exc
    if ts_engine is None:
        if last_ts_exc is not None:
            raise last_ts_exc
        return None

    return ("table_structure_v3", ts_engine)


def _has_fused_rms_norm_ext() -> bool:
    try:
        from paddle.incubate.nn import functional as paddle_inc_fn  # type: ignore
    except Exception:
        return False
    return hasattr(paddle_inc_fn, "fused_rms_norm_ext")


def get_ml_table_engine(ml_lang: str) -> Tuple[str, Any]:
    engine = _ML_ENGINE_CACHE.get(ml_lang)
    if engine is not None:
        return engine

    # Avoid long startup stalls in restricted-network environments.
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

    try:
        import paddleocr  # type: ignore
    except Exception as exc:  # pragma: no cover - depends on optional dependency
        raise RuntimeError(
            "hybrid-ml pipeline requires PaddleOCR. "
            "Install locally with: pip install paddleocr paddlepaddle "
            f"(import failed: {exc})"
        ) from exc

    if hasattr(paddleocr, "PPStructure"):
        ppstructure_cls = getattr(paddleocr, "PPStructure")
        try:
            try:
                engine_obj = ppstructure_cls(show_log=False, lang=ml_lang)
            except TypeError:
                engine_obj = ppstructure_cls(show_log=False)
        except Exception as exc:
            raise RuntimeError(
                "Failed to initialize PaddleOCR PPStructure backend. "
                "If running offline, pre-download models or pass local model dirs. "
                f"Error: {exc}"
            ) from exc
        engine = ("ppstructure_v2", engine_obj)
        _ML_ENGINE_CACHE[ml_lang] = engine
        return engine

    if hasattr(paddleocr, "PPStructureV3"):
        # Some Paddle builds (e.g. older 3.x variants) don't provide fused_rms_norm_ext,
        # which breaks PPStructureV3 optional modules. Prefer lighter table backend in that case.
        if not _has_fused_rms_norm_ext():
            try:
                fallback = _build_table_structure_fallback(paddleocr, ml_lang)
                if fallback is not None:
                    _ML_ENGINE_CACHE[ml_lang] = fallback
                    return fallback
            except Exception:
                # Keep going and let the normal PPStructureV3 + fallback path report detail.
                pass

        ppstructure_v3_cls = getattr(paddleocr, "PPStructureV3")
        ppstructure_v3_kwargs = {
            "lang": ml_lang,
            # Table-only profile to avoid loading heavy optional modules that
            # can trigger binary/op compatibility issues.
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
            "use_seal_recognition": False,
            "use_table_recognition": True,
            "use_formula_recognition": False,
            "use_chart_recognition": False,
            "use_region_detection": False,
            "format_block_content": False,
        }
        try:
            try:
                engine_obj = ppstructure_v3_cls(**ppstructure_v3_kwargs)
            except TypeError:
                # Older/newer API variants may not support the full kwargs.
                try:
                    engine_obj = ppstructure_v3_cls(lang=ml_lang)
                except TypeError:
                    engine_obj = ppstructure_v3_cls()
        except Exception as exc:
            # Fallback: try direct table-structure model (lighter dependency path).
            if hasattr(paddleocr, "TableStructureRecognition"):
                try:
                    fallback = _build_table_structure_fallback(paddleocr, ml_lang)
                    if fallback is None:
                        raise RuntimeError("TableStructureRecognition is unavailable.")
                    engine = fallback
                    _ML_ENGINE_CACHE[ml_lang] = engine
                    return engine
                except Exception as fallback_exc:
                    raise RuntimeError(
                        "Found PaddleOCR PPStructureV3, but failed to initialize it. "
                        "Install extras with: pip install \"paddlex[ocr]\". "
                        "If you see fused_rms_norm_ext errors, use a newer PaddlePaddle build. "
                        "Fallback TableStructureRecognition also failed. "
                        f"PPStructureV3 error: {exc} | fallback error: {fallback_exc}"
                    ) from fallback_exc
            raise RuntimeError(
                "Found PaddleOCR PPStructureV3, but failed to initialize it. "
                "Install extras with: pip install \"paddlex[ocr]\". "
                "If you see fused_rms_norm_ext errors, use a newer PaddlePaddle build. "
                "If running offline, pre-download models or pass local model dirs. "
                f"Error: {exc}"
            ) from exc
        engine = ("ppstructure_v3", engine_obj)
        _ML_ENGINE_CACHE[ml_lang] = engine
        return engine

    raise RuntimeError(
        "PaddleOCR is installed, but neither PPStructure nor PPStructureV3 is available. "
        f"Installed paddleocr version: {getattr(paddleocr, '__version__', 'unknown')}"
    )


def ensure_ml_backend_available(ml_lang: str) -> None:
    _ = get_ml_table_engine(ml_lang)


def extract_ml_table_matrices(image_path: Path, ml_lang: str) -> List[List[List[str]]]:
    backend, engine = get_ml_table_engine(ml_lang)

    try:
        if backend == "ppstructure_v2":
            result = engine(str(image_path))
            matrices: List[List[List[str]]] = []
            if not isinstance(result, list):
                return matrices
            for block in result:
                if not isinstance(block, dict):
                    continue
                if str(block.get("type", "")).lower() != "table":
                    continue
                res = block.get("res")
                html = ""
                if isinstance(res, dict):
                    html = str(res.get("html") or res.get("html_str") or "")
                elif isinstance(res, str):
                    html = res
                if not html:
                    continue
                for table in parse_html_tables(html):
                    if table:
                        matrices.append(table)
            return matrices

        # PaddleOCR >= 3.x result objects.
        if backend == "ppstructure_v3":
            result = engine.predict(
                str(image_path),
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                use_seal_recognition=False,
                use_formula_recognition=False,
                use_chart_recognition=False,
                use_region_detection=False,
                format_block_content=False,
                use_table_recognition=True,
            )
        elif backend == "table_structure_v3":
            if hasattr(engine, "predict"):
                result = engine.predict(str(image_path))
            else:
                result = engine(str(image_path))
        else:
            raise RuntimeError(f"Unsupported ML backend: {backend}")
        return _extract_table_matrices_from_ml_result(result)
    except Exception as exc:
        raise RuntimeError(f"ML table extraction failed for {image_path.name}: {exc}") from exc


def _find_header_row(table: List[List[str]], must_have: Sequence[str]) -> Optional[int]:
    for i, row in enumerate(table[:20]):
        row_u = " ".join(normalize_ws(c).upper() for c in row)
        if all(token in row_u for token in must_have):
            return i
    return None


def _find_col(headers: Sequence[str], candidates: Sequence[str]) -> Optional[int]:
    norm = [normalize_ws(h).upper().replace(" ", "") for h in headers]
    for cand in candidates:
        c = cand.upper().replace(" ", "")
        for idx, h in enumerate(norm):
            if c in h:
                return idx
    return None


def _extract_qty_token(text: str) -> Optional[str]:
    tokens = re.findall(r"\d[\d,\.]*", text)
    for tok in reversed(tokens):
        if QTY_TOKEN_RE.fullmatch(tok):
            return tok
    return None


def _extract_item_token(text: str) -> Optional[str]:
    for tok in re.findall(r"\b\d{1,3}\b", text):
        n = parse_int(tok)
        if n is not None and 0 < n <= 300:
            return tok
    return None


def _extract_diameter_from_text(text: str) -> Optional[str]:
    tokens = re.findall(r"\d+(?:\.\d+)?(?:/\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?(?:/\d+)?)?", text)
    for tok in reversed(tokens):
        dia = parse_diameter_token(tok.replace(" ", ""))
        if dia is not None:
            return dia
    return None


def extract_bom_rows_from_ml_tables(tables: List[List[List[str]]]) -> List[Dict[str, str]]:
    parsed: List[Dict[str, str]] = []
    seen = set()

    for table in tables:
        header_idx = _find_header_row(table, ("DESCRIPTION", "DIAM", "QTY"))
        if header_idx is None:
            continue

        headers = table[header_idx]
        item_idx = _find_col(headers, ("POS", "ITEMNO", "ITEM", "NO"))
        desc_idx = _find_col(headers, ("DESCRIPTION", "DESC"))
        diam_idx = _find_col(headers, ("DIAMETER", "DIAM", "SIZE", "NPD"))
        qty_idx = _find_col(headers, ("QTY", "QUANTITY"))

        for row in table[header_idx + 1 :]:
            cells = [normalize_ws(c) for c in row]
            if not any(cells):
                continue

            row_text = normalize_ws(" ".join(cells))
            row_u = row_text.upper()
            if any(noise in row_u for noise in ("NOTE", "LINE NO", "ISOMETRIC", "POS DESCRIPTION")):
                continue

            item = ""
            if item_idx is not None and item_idx < len(cells):
                item = _extract_item_token(cells[item_idx]) or ""
            if not item:
                item = _extract_item_token(row_text) or ""
            if not item:
                continue

            desc = ""
            if desc_idx is not None and desc_idx < len(cells):
                desc = cells[desc_idx]
            if not desc:
                # Fallback: keep joined text and remove leading item token.
                desc = re.sub(rf"^\s*{re.escape(item)}\s+", "", row_text).strip()
            if not re.search(r"[A-Za-z]", desc):
                continue
            dsc = normalize_ws(desc.split(",", 1)[0])
            dsc = re.sub(r"^[^A-Za-z0-9]+", "", dsc)
            if not dsc:
                continue

            dia_raw = ""
            if diam_idx is not None and diam_idx < len(cells):
                dia_raw = cells[diam_idx]
            diameter = _extract_diameter_from_text(dia_raw) or _extract_diameter_from_text(row_text)
            if not diameter:
                continue

            qty = ""
            if qty_idx is not None and qty_idx < len(cells):
                qty = _extract_qty_token(cells[qty_idx]) or ""
            if not qty:
                qty = _extract_qty_token(row_text) or ""
            if not qty:
                continue

            key = (item, dsc, diameter, qty)
            if key in seen:
                continue
            seen.add(key)
            parsed.append(
                {
                    "Item No.": item,
                    "DSC": dsc,
                    "Diameter": diameter,
                    "QTY": qty,
                }
            )

    parsed.sort(key=lambda r: int(r["Item No."]))
    return parsed


def extract_insulation_entries_from_ml_tables(
    tables: List[List[List[str]]],
) -> List[Tuple[str, str, str]]:
    entries: List[Tuple[str, str, str]] = []
    seen = set()

    for table in tables:
        header_idx = _find_header_row(table, ("INS", "THK"))
        if header_idx is not None:
            headers = table[header_idx]
            dia_idx = _find_col(headers, ("NPD", "DIAMETER", "DIAM", "SIZE"))
            type_idx = _find_col(headers, ("INS", "TYPE"))
            thk_idx = _find_col(headers, ("THK", "THICK"))

            for row in table[header_idx + 1 :]:
                cells = [normalize_ws(c) for c in row]
                if not any(cells):
                    continue
                row_text = normalize_ws(" ".join(cells))

                dia_text = cells[dia_idx] if dia_idx is not None and dia_idx < len(cells) else row_text
                dia = _extract_diameter_from_text(dia_text)

                ins_type = ""
                if type_idx is not None and type_idx < len(cells):
                    m_type = re.search(r"\b([A-Z])\b", cells[type_idx].upper())
                    if m_type:
                        ins_type = m_type.group(1)
                if not ins_type:
                    m_type = re.search(r"\b([A-Z])\b", row_text.upper())
                    if m_type:
                        ins_type = m_type.group(1)

                thk = ""
                if thk_idx is not None and thk_idx < len(cells):
                    m_thk = re.search(r"\b(\d{1,3})\b", cells[thk_idx])
                    if m_thk:
                        thk = m_thk.group(1)
                if not thk:
                    m_thk = re.search(r"\b(\d{1,3})\b", row_text)
                    if m_thk:
                        thk = m_thk.group(1)

                if dia and ins_type and thk:
                    key = (dia, ins_type, thk)
                    if key not in seen:
                        seen.add(key)
                        entries.append(key)
        else:
            for row in table:
                row_text = normalize_ws(" ".join(row))
                m = re.search(r"(?<!\d)(\d+(?:\.\d+)?)\s+([A-Z])\s+(\d{1,3})(?!\d)", row_text.upper())
                if not m:
                    continue
                dia = normalize_output_diameter(m.group(1))
                key = (dia, m.group(2), m.group(3))
                if key not in seen:
                    seen.add(key)
                    entries.append(key)

    return entries


def merge_insulation_entries(
    primary: List[Tuple[str, str, str]],
    secondary: List[Tuple[str, str, str]],
) -> List[Tuple[str, str, str]]:
    out: List[Tuple[str, str, str]] = []
    seen = set()
    for src in (primary, secondary):
        for entry in src:
            if entry in seen:
                continue
            seen.add(entry)
            out.append(entry)
    return out
