from __future__ import annotations

import json
from pathlib import Path
from typing import List, Tuple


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
