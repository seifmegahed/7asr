from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from hasr.reporting import build_gap_report, escape_md_cell, write_csv, write_gap_report, write_markdown


class TestReporting(unittest.TestCase):
    def test_escape_md_cell(self) -> None:
        self.assertEqual(escape_md_cell("A|B"), "A\\|B")

    def test_build_gap_report_detects_missing_items(self) -> None:
        rows = [
            {
                "Test Pack": "TP",
                "Page No.": "2",
                "Is Image Page": "false",
                "Line No.": "L1",
                "ISO No.": "I1",
                "SHEET": "1-1",
                "Item No.": "1",
            },
            {
                "Test Pack": "TP",
                "Page No.": "2",
                "Is Image Page": "false",
                "Line No.": "L1",
                "ISO No.": "I1",
                "SHEET": "1-1",
                "Item No.": "3",
            },
            {
                "Test Pack": "TP",
                "Page No.": "2",
                "Is Image Page": "false",
                "Line No.": "L1",
                "ISO No.": "I1",
                "SHEET": "1-1",
                "Item No.": "3",
            },
        ]

        gap_rows = build_gap_report(rows)
        self.assertEqual(len(gap_rows), 1)
        row = gap_rows[0]
        self.assertEqual(row["Missing Item Nos"], "2")
        self.assertEqual(row["Observed Item Nos"], "1,3")
        self.assertEqual(row["Row Count"], "3")

    def test_write_csv_markdown_and_gap_report(self) -> None:
        rows = [
            {
                "#": "1",
                "Test Pack": "TP",
                "Page No.": "1",
                "Is Image Page": "false",
                "Line No.": "L1",
                "ISO No.": "I1",
                "Subline": "0001",
                "REV.": "0",
                "SHEET": "1-1",
                "Insulation Type": "S",
                "INS THK": "25",
                "Item": "PIPE",
                "DSC": "Pipes|Length",
                "Diameter": "10",
                "QTY": "609",
                "Item No.": "1",
            }
        ]

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_csv = root / "out.csv"
            out_md = root / "out.md"
            out_gap = root / "gap.csv"

            write_csv(rows, out_csv)
            write_markdown(rows, out_md)
            write_gap_report(build_gap_report(rows), out_gap)

            with out_csv.open("r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                got = list(reader)
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["Test Pack"], "TP")

            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("Pipes\\|Length", md_text)

            gap_text = out_gap.read_text(encoding="utf-8")
            self.assertIn("Missing Item Nos", gap_text)


if __name__ == "__main__":
    unittest.main()
