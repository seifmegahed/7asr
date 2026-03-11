from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from hasr.files import collect_pdf_paths, parse_page_filter


class TestFiles(unittest.TestCase):
    def test_collect_pdf_paths_finds_pdf_and_PDF(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.pdf").write_text("x", encoding="utf-8")
            (root / "b.PDF").write_text("x", encoding="utf-8")
            found = collect_pdf_paths(root)
            self.assertEqual([p.name for p in found], ["a.pdf", "b.PDF"])

    def test_collect_pdf_paths_dedupes_resolved_targets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            real = root / "a.pdf"
            real.write_text("x", encoding="utf-8")
            alias = root / "a_alias.PDF"
            try:
                os.symlink(real, alias)
            except OSError:
                self.skipTest("symlink not supported in this environment")
            found = collect_pdf_paths(root)
            self.assertEqual([p.name for p in found], ["a.pdf"])

    def test_parse_page_filter_none(self) -> None:
        self.assertIsNone(parse_page_filter(""))
        self.assertIsNone(parse_page_filter(None))

    def test_parse_page_filter_valid(self) -> None:
        pages = parse_page_filter("4,61-62,10-8")
        self.assertEqual(pages, {4, 8, 9, 10, 61, 62})

    def test_parse_page_filter_invalid_tokens(self) -> None:
        with self.assertRaises(ValueError):
            parse_page_filter(",,")
        with self.assertRaises(ValueError):
            parse_page_filter("abc")
        with self.assertRaises(ValueError):
            parse_page_filter("0")
        with self.assertRaises(ValueError):
            parse_page_filter("1-a")


if __name__ == "__main__":
    unittest.main()
