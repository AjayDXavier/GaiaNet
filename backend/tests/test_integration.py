"""Compatibility tests for the original GaiaNet entrypoints and the research engine."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet import __version__
from gaianet.settings import Settings
import test_ingestion
from test_ingestion import HEADER, QUERY

ROOT = Path(__file__).resolve().parents[2]


def load_legacy(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HistoricalHTTPTests(unittest.TestCase):
    def test_legacy_aliases_keep_authorization(self):
        # Use the same fixture transport as the original v1.0 ingestion tests.
        fixture = test_ingestion.IngestionTests("test_health")
        fixture.setUp()
        try:
            client = fixture.client
            self.assertEqual(client.get("/").json(), client.get("/health").json())
            self.assertEqual(client.post("/ingest/gbif", json=QUERY).status_code, 401)
            self.assertEqual(client.post("/ingest/gbif", headers=HEADER, json={}).status_code, 422)
            self.assertEqual(client.post("/", headers=HEADER, json=QUERY).status_code, 405)
            self.assertEqual(fixture.calls, [])
            result = client.post("/ingest/gbif", headers=HEADER, json=QUERY)
            self.assertEqual(result.status_code, 202, result.text)
            canonical = client.post("/v1/ingestion/gbif/jobs", headers=HEADER, json=QUERY)
            self.assertEqual(result.json()["id"], canonical.json()["id"])
            self.assertEqual(len(fixture.calls), 1)
        finally:
            fixture.tearDown()

    def test_alias_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            with TestClient(create_app(Settings(Path(tmp)))) as client:
                self.assertEqual(client.post("/ingest/gbif", headers=HEADER, json=QUERY).status_code, 503)


class OriginalEntrypointsTests(unittest.TestCase):
    def test_legacy_launcher_delegates_to_new_backend(self):
        old = load_legacy("gaianet-ingestor/main.py", "original_gaianet_launcher")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"GAIANET_DATA_DIR":tmp}):
                with TestClient(old.create_app(settings=Settings(Path(tmp)))) as client:
                    self.assertEqual(client.get("/").json()["version"], __version__)
                    self.assertEqual(client.get("/research/atlas").status_code, 200)
                self.assertEqual(os.environ["GAIANET_DATA_DIR"],tmp)

    def test_iucn_entrypoint_passes_only_local_import_arguments(self):
        old = load_legacy("iucn_ingest/iucn_ingest.py","original_iucn_launcher")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"GAIANET_DATA_DIR":tmp}), patch("gaianet.reference_import.main") as delegate:
                old.main(["authorized.csv","--release","2026-2"])
                delegate.assert_called_once_with(["iucn","authorized.csv","--release","2026-2"])
                self.assertEqual(os.environ["GAIANET_DATA_DIR"],tmp)

    def test_dashboard_preserves_species_detection_and_atlas_link(self):
        import ast
        source=(ROOT/"app.py").read_text(encoding="utf-8")
        tree=ast.parse(source)
        functions={n.name for n in ast.walk(tree) if isinstance(n,ast.FunctionDef)}
        self.assertIn("gemini_species_analysis",functions)
        self.assertIn("load_clip",functions)
        self.assertIn("gemini_population_forecast",functions)
        self.assertIn("Species Detection",source)
        self.assertIn("http://127.0.0.1:8000/research/atlas",source)
        # No hard-coded service account path or automatic WDPA row query.
        self.assertNotIn('os.environ["GOOGLE_APPLICATION_CREDENTIALS"]',source)
        self.assertNotIn("bq_client.query",source)


if __name__=="__main__":
    unittest.main()
