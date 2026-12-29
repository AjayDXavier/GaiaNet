"""Legacy optional-model regression tests without requiring native ML packages."""
import ast
import json
import re
from urllib.parse import urlencode, urlsplit, parse_qs
from pathlib import Path
import unittest
from unittest.mock import Mock, MagicMock

ROOT = Path(__file__).resolve().parents[2]


class LegacyInferenceTests(unittest.TestCase):
    def setUp(self):
        source = (ROOT/"app.py").read_text(encoding="utf-8")
        self.tree = ast.parse(source)
        names = {"model_failure", "clip_species_analysis", "safe_model_request",
                 "model_error_message", "available_generation_models",
                 "generate_gemini_json", "safe_json_parse", "list_gemini_models", "atlas_candidate_url"}
        functions = [item for item in self.tree.body
                     if isinstance(item, ast.FunctionDef) and item.name in names]
        self.scope = {'HAS_GEMINI': False, 're': re, 'json': json,
                      'TRANSPORT_ERRORS': (TimeoutError, OSError), 'urlencode': urlencode}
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

    def test_cloud_http_categories_are_safe(self):
        for code, expected in [(400, "request rejected"), (401, "access denied"),
                               (403, "access denied"), (404, "not found"),
                               (429, "quota"), (503, "provider service error")]:
            with self.subTest(code=code):
                exc = RuntimeError("secret-api-key and private URL")
                exc.code = code
                outcome = self.scope["safe_model_request"](Mock(side_effect=exc))
                self.assertIn(expected, outcome["error"])
                self.assertIn(str(code), outcome["error"])
                self.assertNotIn("secret", outcome["error"])
                self.assertIsNone(outcome["parsed"])

    def test_model_catalog_only_generation_models(self):
        models = [Mock(name="unused"), Mock(name="unused"), Mock(name="unused")]
        models[0].name = "models/gemini-test-flash"
        models[0].supported_actions = ["generateContent"]
        models[1].name = "models/gemini-embedding"
        models[1].supported_actions = ["embedContent"]
        models[2].name = "models/imagen-test"
        models[2].supported_actions = ["generateContent"]
        self.assertEqual(self.scope["available_generation_models"](models),
                         ["gemini-test-flash"])

    def test_modern_sdk_listing_is_metadata_only(self):
        genai = MagicMock()
        client = genai.Client.return_value.__enter__.return_value
        model = Mock()
        model.name = "models/gemini-test-flash"
        model.supported_actions = ["generateContent"]
        client.models.list.return_value = [model]
        self.scope["genai"] = genai
        self.assertEqual(self.scope["list_gemini_models"]("fake"), ["gemini-test-flash"])
        genai.Client.assert_called_once_with(api_key="fake", vertexai=False)
        client.models.generate_content.assert_not_called()

    def test_modern_sdk_image_and_json_request(self):
        genai = MagicMock()
        types = Mock()
        client = genai.Client.return_value.__enter__.return_value
        client.models.generate_content.return_value.text = '{"species_detected":[]}'
        self.scope.update(genai=genai, types=types, GEMINI_READY=True,
                          GEMINI_KEY="fake", GEMINI_MODEL="gemini-test-flash")
        result = self.scope["generate_gemini_json"]("prompt", b"jpeg")
        types.Part.from_bytes.assert_called_once_with(data=b"jpeg", mime_type="image/jpeg")
        types.GenerateContentConfig.assert_called_once_with(
            temperature=0.1, top_p=0.9, response_mime_type="application/json")
        client.models.generate_content.assert_called_once_with(
            model="gemini-test-flash", contents=["prompt", types.Part.from_bytes.return_value],
            config=types.GenerateContentConfig.return_value)
        self.assertEqual(result["parsed"], {"species_detected": []})

    def test_empty_or_invalid_cloud_result_is_not_success(self):
        genai = MagicMock()
        client = genai.Client.return_value.__enter__.return_value
        self.scope.update(genai=genai, types=Mock(), GEMINI_READY=True,
                          GEMINI_KEY="fake", GEMINI_MODEL="gemini-test-flash")
        for raw in (None, "not JSON", "[]"):
            client.models.generate_content.return_value.text = raw
            result = self.scope["generate_gemini_json"]("prompt")
            self.assertIsNone(result["parsed"])
            self.assertTrue(result["error"])

    def test_atlas_handoff_contains_only_valid_candidate_fragment(self):
        url = urlsplit(self.scope["atlas_candidate_url"]("  URSUS ARCTOS "))
        self.assertEqual(url.scheme, "http")
        self.assertEqual(url.netloc, "127.0.0.1:8000")
        self.assertEqual(url.path, "/research/atlas")
        self.assertEqual(url.query, "")
        self.assertEqual(parse_qs(url.fragment), {"candidate": ["Ursus arctos"]})
        for invalid in ("Grizzly", "Ursus arctos horribilis", "Ursus arctos&token=secret", None, {}):
            self.assertIsNone(self.scope["atlas_candidate_url"](invalid))

if __name__=="__main__":
    unittest.main()
