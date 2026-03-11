from __future__ import annotations

import unittest

from hasr.core import (
    build_insulation_lookup,
    extract_bom_rows_from_words,
    lookup_insulation,
    normalize_output_diameter,
    parse_bom_rows_from_text,
    parse_footer_metadata,
    parse_insulation_map,
    parse_item_no_and_desc_from_body,
    parse_line_main_diameter,
    parse_tesseract_words,
)


class TestCoreParsing(unittest.TestCase):
    def test_normalize_output_diameter(self) -> None:
        self.assertEqual(normalize_output_diameter("10X2"), "10")
        self.assertEqual(normalize_output_diameter("6x4"), "6")
        self.assertEqual(normalize_output_diameter("3/4"), "0.75")
        self.assertEqual(normalize_output_diameter("10.0"), "10")

    def test_parse_line_main_diameter(self) -> None:
        self.assertEqual(parse_line_main_diameter('10"-RES-1A01001004-BCS3A00-S'), "10")
        self.assertEqual(parse_line_main_diameter("0.75-RES-1A01501008-BCS3A00-S"), "0.75")
        self.assertIsNone(parse_line_main_diameter("RES-LINE-WITHOUT-DIAM"))

    def test_parse_insulation_map(self) -> None:
        text = "\n".join(
            [
                "10 S 25 L P S 1",
                "6 S 65 LPS2",
                "SOME-PID-LINE 12 H 4 H 50",
            ]
        )
        entries = parse_insulation_map(text)
        self.assertIn(("10", "S", "25"), entries)
        self.assertIn(("6", "S", "65"), entries)
        self.assertIn(("4", "H", "50"), entries)

    def test_parse_footer_metadata(self) -> None:
        flat = (
            '10"-RES-1A01001004-BCS3A00-S '
            "1A01A01-RES-1A01001004 "
            "ISO RES 1A01 001004 0001 01 05 0"
        )
        meta = parse_footer_metadata(flat)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["line_no"], '10"-RES-1A01001004-BCS3A00-S')
        self.assertEqual(meta["iso_no"], "1A01A01-RES-1A01001004")
        self.assertEqual(meta["subline"], "0001")
        self.assertEqual(meta["sheet"], "1-5")

    def test_build_and_lookup_insulation(self) -> None:
        entries = [("10", "S", "25"), ("6", "S", "65")]
        dia_map, default_pair = build_insulation_lookup(entries, '10"-RES-1A01001004-BCS3A00-S')
        self.assertEqual(default_pair, ("S", "25"))
        self.assertEqual(lookup_insulation("6", dia_map, default_pair), ("S", "65"))
        self.assertEqual(lookup_insulation("2", dia_map, default_pair), ("S", "25"))

    def test_parse_item_no_and_desc_from_body(self) -> None:
        item_no, desc = parse_item_no_and_desc_from_body("3 90 Elb LR, A234")
        self.assertEqual(item_no, "3")
        self.assertEqual(desc, "90 Elb LR")
        self.assertEqual(parse_item_no_and_desc_from_body("No item here"), (None, None))

    def test_parse_bom_rows_from_text(self) -> None:
        raw = "\n".join(
            [
                "BILL OF MATERIAL",
                "POS DESCRIPTION DIAMETER QTY",
                " 1 Pipes, ASTM A106 10 609",
            ]
        )
        rows = parse_bom_rows_from_text(raw)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Item No."], "1")
        self.assertEqual(rows[0]["DSC"], "Pipes")
        self.assertEqual(rows[0]["Diameter"], "10")
        self.assertEqual(rows[0]["QTY"], "609")

    def test_parse_tesseract_words_and_extract_rows(self) -> None:
        tsv = "\n".join(
            [
                "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
                "5\t1\t1\t1\t1\t1\t5000\t100\t200\t50\t95\tDESCRIPTION",
                "5\t1\t1\t1\t1\t2\t6500\t100\t150\t50\t95\tDIAMETER",
                "5\t1\t1\t1\t1\t3\t6800\t100\t100\t50\t95\tQTY",
                "5\t1\t1\t1\t2\t1\t5000\t300\t50\t40\t95\t1",
                "5\t1\t1\t1\t2\t2\t5100\t300\t250\t40\t95\tPipes,",
                "5\t1\t1\t1\t2\t3\t6500\t300\t60\t40\t95\t10",
                "5\t1\t1\t1\t2\t4\t6800\t300\t60\t40\t95\t2",
            ]
        )
        words = parse_tesseract_words(tsv)
        self.assertGreaterEqual(len(words), 4)
        rows = extract_bom_rows_from_words(words)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Item No."], "1")
        self.assertEqual(rows[0]["Diameter"], "10")
        self.assertEqual(rows[0]["QTY"], "2")


if __name__ == "__main__":
    unittest.main()
