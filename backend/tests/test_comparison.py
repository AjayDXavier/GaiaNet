"""Paired all-taxa grid and explicit synthetic demo regression checks."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import HEADER, QUERY, create_job
from test_spatial import records


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.store = Store(root/"gaianet.sqlite3")
        self.gbif, self.iucn, self.power, self.protected = (Mock() for _ in range(4))
        self.client = self.enterContext(TestClient(create_app(
            Settings(root, operator_token="fixture-token", reference_access_enabled=True),
            client=self.gbif, iucn_client=self.iucn, power_client=self.power,
            protected_client=self.protected)))
        self.first = create_job(self.store, [
            *records(1, 12, 78.4321,17.6543),
            *records(40, 20, 79.4,18.4),
            *records(80, 12, 80.4,19.4),  # retained only baseline
            *records(100, 9, 81.4,20.4), # suppressed baseline
            *records(130, 10, 180,90),
        ], key="baseline")
        self.second = create_job(self.store, [
            *records(1, 18, 78.4321,17.6543, names=("Example alpha","Example beta","Example gamma","Example delta")),
            *records(40, 10, 79.4,18.4),
            *records(80, 9, 80.4,19.4),  # suppressed follow-up
            *records(100, 12, 81.4,20.4),
            *records(130, 10,-180,89.8), # canonical same cell
            *records(150, 11, 82.4,21.4),
        ], key="followup", query={**QUERY,"start_date":"2025-11-03","end_date":"2025-11-04"})
        self.url = "/v1/research/compare"

    def compare(self, a=None,b=None,headers=HEADER,**kwargs):
        return self.client.post(self.url,headers=headers,json={
            "baseline_job_id":a or self.first,"followup_job_id":b or self.second,**kwargs})

    def test_shared_retention_and_signed_metrics(self):
        r=self.compare()
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        x=r.json()
        self.assertEqual(x["mode"],"local_import_comparison")
        self.assertEqual(x["baseline"]["doi"],"10.test/fixture")
        self.assertEqual(x["followup"]["id"],self.second)
        self.assertEqual(x["analysis"]["window_days"],2)
        self.assertEqual(x["analysis"]["shared_cells"],3)
        self.assertEqual(x["analysis"]["baseline_shared_records"],42)
        self.assertEqual(x["analysis"]["followup_shared_records"],38)
        self.assertEqual(x["analysis"]["delta_shared_records"],-4)
        self.assertEqual(x["analysis"]["cells_with_more_records"],1)
        self.assertEqual(x["analysis"]["cells_with_fewer_records"],1)
        self.assertEqual(x["analysis"]["cells_with_same_records"],1)
        self.assertEqual(x["analysis"]["max_abs_delta"]["delta_records"],10)
        self.assertEqual([f["id"] for f in x["features"]],["79:18","78:17","-180:89"])
        p=x["features"][1]["properties"]
        self.assertEqual((p["baseline_records"],p["followup_records"],p["delta_records"],p["delta_names"]),(12,18,6,1))
        self.assertAlmostEqual(p["delta_dataset_share_pp"],8.33,places=2)
        for forbidden in ("78.4321","17.6543","Example alpha","80:19","81:20","82:21","fixture-source","gbif_id"):
            self.assertNotIn(forbidden,r.text)
        self.gbif.submit.assert_not_called();self.iucn.lookup.assert_not_called();self.power.daily.assert_not_called()

    def test_pagination_preserves_full_scale(self):
        a=self.compare(limit=1).json()
        b=self.compare(limit=1,offset=1).json()
        c=self.compare(limit=1,offset=2).json()
        self.assertEqual(a["features"]+b["features"]+c["features"],self.compare().json()["features"])
        self.assertIsNone(c["analysis"]["next_offset"])
        self.assertEqual(a["analysis"]["max_abs_delta"],c["analysis"]["max_abs_delta"])
        self.assertEqual(a["analysis"]["shared_cells"],c["analysis"]["shared_cells"])
        self.assertEqual(self.compare(offset=100).json()["features"],[])

    def test_no_common_cells_has_no_change_inferred(self):
        other=create_job(self.store,records(1,12,10,10),key="other",
                         query={**QUERY,"start_date":"2025-11-05","end_date":"2025-11-06"})
        x=self.compare(b=other).json()
        self.assertEqual(x["features"],[])
        self.assertEqual(x["analysis"]["shared_cells"],0)
        self.assertIsNone(x["analysis"]["delta_shared_records"])
        self.assertIsNone(x["analysis"]["baseline_shared_records"])
        self.assertIsNone(x["analysis"]["followup_shared_records"])

    def test_reject_incompatible_queries_and_guards(self):
        self.assertEqual(self.compare(headers={}).status_code,401)
        self.assertEqual(self.compare(a=self.second,b=self.first).status_code,409)
        self.assertEqual(self.compare(b=self.first).status_code,409)
        self.assertEqual(self.compare(b="missing").status_code,404)
        for key,q in [
            ("overlap",{**QUERY,"start_date":"2025-11-02","end_date":"2025-11-03"}),
            ("duration",{**QUERY,"start_date":"2025-11-07","end_date":"2025-11-09"}),
            ("country",{**QUERY,"country":"US","start_date":"2025-11-03","end_date":"2025-11-04"}),
            ("invalid",{"country":"IN","start_date":"2025-11-09"}),
        ]:
            job=create_job(self.store,[],key=key,query=q)
            self.assertEqual(self.compare(b=job).status_code,409,key)
        pending=create_job(self.store,[],key="pending",query={**QUERY,"start_date":"2025-12-01","end_date":"2025-12-02"},complete=False)
        self.assertEqual(self.compare(b=pending).status_code,409)
        self.assertEqual(self.compare(scientific_name="Example alpha").status_code,422)
        self.assertEqual(self.compare(limit=1001).status_code,422)

    def test_demo_explicitly_fictional_no_database_writes(self):
        before=self.store.list()
        self.assertEqual(self.client.get(self.url+"/demo").status_code,401)
        demo=self.client.get(self.url+"/demo",headers=HEADER).json()
        self.assertEqual(demo["mode"],"synthetic_demo")
        self.assertGreater(demo["analysis"]["shared_cells"],0)
        self.assertFalse("doi" in demo["baseline"])
        self.assertEqual(self.store.list(),before)
        self.assertTrue(all(min(f["properties"]["baseline_records"],f["properties"]["followup_records"])>=10 for f in demo["features"]))

if __name__=="__main__":
    unittest.main()
