import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from gaianet import __version__
from gaianet.api import create_app
from gaianet.reference_data import ReferenceStore
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import HEADER,QUERY,create_job,row
from test_reference_data import IUCN_MANIFEST,iucn_fixture

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)
        store=Store(self.path/"gaianet.sqlite3")
        self.first=create_job(store,[row(1)],key="first")
        self.second=create_job(store,[row(2)],key="second",query={**QUERY,"start_date":"2025-10-01"})
        create_job(store,[],key="pending",query={**QUERY,"start_date":"2025-09-01"},complete=False)
        ReferenceStore(self.path/"references.sqlite3").import_file(
            iucn_fixture(self.path/"iucn.csv"),IUCN_MANIFEST,authorized_storage=True)
        self.client=self.enterContext(TestClient(create_app(Settings(self.path,operator_token="fixture-token",
            reference_access_enabled=True,reference_live_enabled=True,iucn_token="secret-fixture-token"))))

    def test_discovery_and_pagination(self):
        a=self.client.get("/v1/research/workspace?limit=1",headers=HEADER)
        self.assertEqual(a.status_code,200,a.text)
        v=a.json()
        self.assertEqual(v["version"],__version__)
        self.assertEqual(v["total_imported_jobs"],2)
        self.assertEqual(v["next_offset"],1)
        self.assertEqual(v["capabilities"]["iucn_local_snapshots"],1)
        self.assertTrue(v["capabilities"]["iucn_token_configured"])
        self.assertFalse(v["capabilities"]["climate_live_enabled"])
        b=self.client.get("/v1/research/workspace?limit=1&offset=1",headers=HEADER).json()
        self.assertIsNone(b["next_offset"])
        self.assertEqual({v["jobs"][0]["id"],b["jobs"][0]["id"]},{self.first,self.second})
        for secret in ("secret-fixture-token","download_link","permission_reference","fingerprint","pending"):
            self.assertNotIn(secret,a.text)
        self.assertEqual(a.headers["Cache-Control"],"no-store")

    def test_guard_and_shell(self):
        self.assertEqual(self.client.get("/v1/research/workspace").status_code,401)
        self.assertEqual(self.client.get("/v1/research/workspace?limit=101",headers=HEADER).status_code,422)
        shell=self.client.get("/research/atlas")
        self.assertIn("Find imported jobs",shell.text)
        self.assertIn("Clear session",shell.text)
        self.assertNotIn(self.first,shell.text)
        self.assertNotIn("fixture-token",shell.text)
        self.assertIn("connect-src 'self'",shell.headers["Content-Security-Policy"])
        self.assertEqual(shell.headers["Cache-Control"],"no-store")

if __name__=="__main__":
    unittest.main()
