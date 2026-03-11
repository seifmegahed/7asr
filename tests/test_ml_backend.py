from __future__ import annotations

import types
import unittest
from unittest.mock import patch

import hasr.ml as ml


class TestMlBackend(unittest.TestCase):
    def setUp(self) -> None:
        ml._ML_ENGINE_CACHE.clear()

    def tearDown(self) -> None:
        ml._ML_ENGINE_CACHE.clear()

    def test_extract_table_matrices_from_nested_html(self) -> None:
        result = [
            {
                "table_res_list": [
                    {"pred_html": "<table><tr><td>A</td><td>B</td></tr></table>"}
                ]
            }
        ]
        tables = ml._extract_table_matrices_from_ml_result(result)
        self.assertEqual(tables, [[[
            "A",
            "B",
        ]]])

    def test_get_ml_table_engine_uses_ppstructure_v2_when_available(self) -> None:
        class FakePPStructure:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        fake_module = types.SimpleNamespace(
            __version__="test",
            PPStructure=FakePPStructure,
        )

        with patch.dict("sys.modules", {"paddleocr": fake_module}):
            backend, engine = ml.get_ml_table_engine("en")

        self.assertEqual(backend, "ppstructure_v2")
        self.assertIsInstance(engine, FakePPStructure)

    def test_get_ml_table_engine_falls_back_to_table_structure(self) -> None:
        class FakePPStructureV3:
            def __init__(self, **kwargs):
                raise RuntimeError("missing fused op")

        class FakeTableStructureRecognition:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        fake_module = types.SimpleNamespace(
            __version__="test",
            PPStructureV3=FakePPStructureV3,
            TableStructureRecognition=FakeTableStructureRecognition,
        )

        with patch.dict("sys.modules", {"paddleocr": fake_module}), patch(
            "hasr.ml._has_fused_rms_norm_ext", return_value=False
        ):
            backend, engine = ml.get_ml_table_engine("en")

        self.assertEqual(backend, "table_structure_v3")
        self.assertIsInstance(engine, FakeTableStructureRecognition)

    def test_get_ml_table_engine_reports_import_failure(self) -> None:
        original_import = __import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "paddleocr":
                raise ImportError("simulated")
            return original_import(name, globals, locals, fromlist, level)

        with patch("builtins.__import__", side_effect=fake_import):
            with self.assertRaises(RuntimeError) as ctx:
                ml.get_ml_table_engine("en")
        self.assertIn("requires PaddleOCR", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
