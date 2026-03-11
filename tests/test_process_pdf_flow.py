from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hasr.core import process_pdf


SAMPLE_PAGE_TEXT = "\n".join(
    [
        "BILL OF MATERIAL",
        "POS DESCRIPTION DIAMETER QTY",
        " 1 Pipes, ASTM A106 10 609",
        " 3 90 Elb LR, ASTM A234 10X2 1",
        "10 S 25 L P S 1",
        '10"-RES-1A01001004-BCS3A00-S',
        "1A01A01-RES-1A01001004",
        "ISO RES 1A01 001004 0001 01 05 0",
    ]
)


class TestProcessPdfFlow(unittest.TestCase):
    def test_process_pdf_text_path_with_page_filter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdf = root / "TP-001.pdf"
            pdf.write_text("fake", encoding="utf-8")
            temp_root = root / ".tmp"

            def fake_run_checked(cmd, capture_text=False, progress_label=""):
                if "-sDEVICE=txtwrite" in cmd:
                    out_path = Path(cmd[cmd.index("-o") + 1])
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_text(SAMPLE_PAGE_TEXT, encoding="utf-8")
                    return ""
                raise AssertionError(f"unexpected command: {cmd}")

            classifier = [("PIPE", ["pipes"]), ("ELB", ["elb"])]

            with patch("hasr.core.run_checked", side_effect=fake_run_checked), patch(
                "hasr.core.ocr_page_rows", side_effect=AssertionError("ocr_page_rows should not be called")
            ):
                rows = process_pdf(
                    pdf_path=pdf,
                    classifier=classifier,
                    temp_root=temp_root,
                    keep_tmp=False,
                    show_progress=False,
                    page_filter={1},
                    skip_image_pages=False,
                    pipeline="classic",
                    ml_lang="en",
                )

            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["Test Pack"], "TP-001")
            self.assertEqual(rows[0]["Page No."], "1")
            self.assertEqual(rows[0]["Insulation Type"], "S")
            self.assertEqual(rows[0]["INS THK"], "25")
            self.assertEqual(rows[0]["Item"], "PIPE")
            self.assertEqual(rows[1]["Item"], "ELB")

    def test_process_pdf_skip_image_pages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdf = root / "TP-002.pdf"
            pdf.write_text("fake", encoding="utf-8")
            temp_root = root / ".tmp"

            def fake_run_checked(cmd, capture_text=False, progress_label=""):
                if "-sDEVICE=txtwrite" in cmd:
                    out_path = Path(cmd[cmd.index("-o") + 1])
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_text("tiny", encoding="utf-8")
                    return ""
                raise AssertionError(f"unexpected command: {cmd}")

            with patch("hasr.core.run_checked", side_effect=fake_run_checked):
                rows = process_pdf(
                    pdf_path=pdf,
                    classifier=[],
                    temp_root=temp_root,
                    keep_tmp=False,
                    show_progress=False,
                    page_filter={1},
                    skip_image_pages=True,
                    pipeline="classic",
                    ml_lang="en",
                )

            self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
