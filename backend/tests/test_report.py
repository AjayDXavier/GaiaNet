import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet import __version__
from gaianet.report import escaped
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import HEADER,QUERY,create_job,row
from test_coverage import occurrence

class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)
        self.store=Store(self.path/"gaianet.sqlite3")
        self.job=create_job(self.store,[occurrence(i,78.123456,17.123456) for i in range(1,13)]
            +[occurrence(15,10.777777,20.777777),row(16)])
        self.iucn,self.pp,self.power=Mock(),Mock(),Mock()
        self.client=self.enterContext(TestClient(create_app(Settings(self.path,operator_token="fixture-token",
            reference_access_enabled=True),iucn_client=self.iucn,protected_client=self.pp,power_client=self.power)))
        self.url=f"/v1/research/jobs/{self.job}/report"

    def test_report_provenance_and_omits_coordinates(self):
        r=self.client.get(self.url,headers=HEADER)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        a=r.json();self.assertEqual(a["gaianet_version"],__version__)
        self.assertEqual(a["ingestion"]["imported"],14)
        self.assertEqual(a["quality"]["records_without_reported_name"],1)
        self.assertEqual(a["grid"]["retained_cells"],1)
        self.assertEqual(a["grid"]["retained_records"],13)
        self.assertEqual(a["gbif"]["archive_sha256"],"f"*64)
        self.assertEqual(a["gbif"]["doi"],"10.test/fixture")
        self.assertEqual(set(a["external_evidence"].values()),{"excluded"})
        for secret in ("78.123456","17.123456","10.777777","20.777777","fixture-token","assessment_id",'"geometry"','"coordinates"','"gbif_id"'):
            self.assertNotIn(secret,r.text)
        self.iucn.lookup.assert_not_called();self.pp.lookup.assert_not_called();self.power.daily.assert_not_called()

    def test_markdown_and_auth(self):
        r=self.client.get(self.url,headers=HEADER,params={"format":"markdown"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn("text/markdown",r.headers["Content-Type"])
        self.assertIn(".md",r.headers["Content-Disposition"])
        self.assertIn("Internal GBIF aggregate",r.text)
        self.assertIn("| Imported occurrence records | 14 |",r.text)
        self.assertIn("Archive SHA-256",r.text)
        self.assertIn("Interpretation and limitations",r.text)
        self.assertEqual(self.client.get(self.url).status_code,401)
        self.assertEqual(self.client.get(self.url,headers=HEADER,params={"format":"pdf"}).status_code,422)
        self.assertNotIn("\n",escaped("a\n<script>"))
        self.assertIn(r"\<script\>",escaped("<script>"))

    def test_empty_and_pending(self):
        empty=create_job(self.store,[],key="empty",query={**QUERY,"start_date":"2025-09-01"})
        r=self.client.get(f"/v1/research/jobs/{empty}/report",headers=HEADER)
        self.assertEqual(r.status_code,200,r.text)
        self.assertIsNone(r.json()["grid"]["retained_record_share"])
        pending=create_job(self.store,[],key="pending",query={**QUERY,"start_date":"2025-08-01"},complete=False)
        self.assertEqual(self.client.get(f"/v1/research/jobs/{pending}/report",headers=HEADER).status_code,409)

if __name__=="__main__":
    unittest.main()
