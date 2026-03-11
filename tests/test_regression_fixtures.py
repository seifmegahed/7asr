from __future__ import annotations

import unittest
from pathlib import Path

from hasr.core import parse_bom_rows_from_text, parse_footer_metadata, parse_insulation_map


class TestRegressionFixtures(unittest.TestCase):
    def test_regression_fixture_page_text(self) -> None:
        fixture = Path("tests/fixtures/page_text_regression_01.txt")
        raw_text = fixture.read_text(encoding="utf-8")

        rows = parse_bom_rows_from_text(raw_text)
        self.assertEqual(len(rows), 2)

        self.assertEqual(rows[0]["Item No."], "1")
        self.assertEqual(rows[0]["DSC"], "Pipes")
        self.assertEqual(rows[0]["Diameter"], "10")
        self.assertEqual(rows[0]["QTY"], "609")

        self.assertEqual(rows[1]["Item No."], "3")
        self.assertEqual(rows[1]["DSC"], "90 Elb LR")
        self.assertEqual(rows[1]["Diameter"], "10")
        self.assertEqual(rows[1]["QTY"], "1")

        ins = parse_insulation_map(raw_text)
        self.assertIn(("10", "S", "25"), ins)

        meta = parse_footer_metadata(raw_text)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["sheet"], "1-5")
        self.assertEqual(meta["subline"], "0001")


if __name__ == "__main__":
    unittest.main()
