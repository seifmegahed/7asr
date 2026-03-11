from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hasr.classifier import classify_item, load_classifier


class TestClassifier(unittest.TestCase):
    def test_load_classifier_missing_file(self) -> None:
        missing = Path(tempfile.gettempdir()) / "does_not_exist_7asr.json"
        self.assertEqual(load_classifier(missing), [])

    def test_load_classifier_classes_shape(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cfg.json"
            path.write_text(
                json.dumps({"classes": {"PIPE": ["pipe", "pipes"], "ELB": ["elb"]}}),
                encoding="utf-8",
            )
            self.assertEqual(
                load_classifier(path),
                [("PIPE", ["pipe", "pipes"]), ("ELB", ["elb"])],
            )

    def test_load_classifier_item_classes_shape(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cfg.json"
            path.write_text(
                json.dumps(
                    {
                        "item_classes": [
                            {"item": "VLV", "keywords": ["valve", "gat"]},
                            {"item": "BAD", "keywords": "not-a-list"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(load_classifier(path), [("VLV", ["valve", "gat"])])

    def test_load_classifier_flat_shape(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cfg.json"
            path.write_text(json.dumps({"TEE": ["tee"], "X": "bad"}), encoding="utf-8")
            self.assertEqual(load_classifier(path), [("TEE", ["tee"])])

    def test_classify_prefers_longer_keyword(self) -> None:
        classifier = [
            ("ELB", ["elb"]),
            ("45 ELB", ["45 elb"]),
        ]
        self.assertEqual(classify_item("45 Elb LR", classifier), "45 ELB")

    def test_classify_tie_breaks_by_config_order(self) -> None:
        classifier = [
            ("FIRST", ["tee"]),
            ("SECOND", ["tee"]),
        ]
        self.assertEqual(classify_item("Eq Tee", classifier), "FIRST")


if __name__ == "__main__":
    unittest.main()
