"""Legacy optional-model regression tests without requiring native ML packages."""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]


class LegacyInferenceTests(unittest.TestCase):
    def setUp(self):
        source = (ROOT/"app.py").read_text(encoding="utf-8")
        self.tree = ast.parse(source)
        names = {"model_failure", "clip_species_analysis", "safe_model_request"}
        functions = [item for item in self.tree.body
                     if isinstance(item, ast.FunctionDef) and item.name in names]
        self.scope = {}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "legacy_functions", "exec"),
             self.scope)

    def test_clip_is_imported_lazily(self):
        imports = [item for item in self.tree.body if isinstance(item, (ast.Import,ast.ImportFrom))]
        self.assertFalse(any("transformers" in ast.unparse(item) or "torch" in ast.unparse(item)
                             for item in imports))
        loader = next(item for item in self.tree.body
                      if isinstance(item,ast.FunctionDef) and item.name=="load_clip")
        self.assertIn("from transformers import pipeline",ast.unparse(loader))
        calls = [node for item in self.tree.body if isinstance(item,(ast.Assign,ast.Expr)) for node in ast.walk(item)
                 if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=="load_clip"]
        self.assertFalse(calls)

    def test_blocked_clip_has_no_fabricated_result(self):
        self.scope["load_clip"] = Mock(side_effect=ImportError("DLL policy blocked"))
        outcome = self.scope["clip_species_analysis"](object(),["bird","tiger"])
        self.assertIsNone(outcome["parsed"])
        self.assertIsNone(outcome["raw"])
        self.assertIn("Application Control",outcome["error"])

    def test_clip_ranking_not_claimed_as_verified_species(self):
        classifier = Mock(return_value=[{"label":"bird","score":0.9}])
        self.scope["load_clip"] = Mock(return_value=classifier)
        img=object()
        outcome=self.scope["clip_species_analysis"](img,["bird","tiger"])
        classifier.assert_called_once_with(img,candidate_labels=["bird","tiger"])
        self.assertIsNone(outcome["parsed"]["count"])
        self.assertEqual(outcome["parsed"]["species_detected"][0]["scientific_name"],"")
        self.assertIn("unverified",outcome["parsed"]["species_detected"][0]["confidence"])

    def test_failed_cloud_request_is_controlled(self):
        outcome=self.scope["safe_model_request"](Mock(side_effect=RuntimeError("private upstream details")))
        self.assertIsNone(outcome["parsed"])
        self.assertNotIn("private",outcome["error"])

if __name__=="__main__":
    unittest.main()
