import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.reference_data import ReferenceStore
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import HEADER,QUERY,create_job,row
from test_reference_data import IUCN_MANIFEST,iucn_fixture

class RiskTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)
        self.store=Store(self.path/"gaianet.sqlite3")
        self.refs=ReferenceStore(self.path/"references.sqlite3")
        self.iucn=Mock()
        self.client=self.enterContext(TestClient(create_app(Settings(self.path,operator_token="fixture-token",
            reference_access_enabled=True),iucn_client=self.iucn)))
        self.job=create_job(self.store,[
            row(1,"Example alpha","101"),row(2,"Example alpha","101"),
            row(3,"Example beta","102"),row(4,"Example gamma","103"),
            row(5,"Example delta","104"),row(6,"Example epsilon","105"),
            row(7,"Example zeta","105"),row(8,"Example eta","106"),row(9,"Example eta"),
            row(10,"Example theta","107"),row(11,"Example theta","108"),row(12),
            row(13,"Example iota","109")])
        self.batch=self.refs.import_file(iucn_fixture(self.path/"iucn.csv",[
            ["Example alpha","1001","EN","1","true","2025"],
            ["Example beta","1002","LC","1","true","2025"],
            ["Example gamma","1003","CR","1","true","2025"],
            ["Example gamma","1004","VU","1","true","2025"],
            ["Example delta","1005","EN","2","true","2025"],
            ["Example delta","1006","VU","1","false","2020"],
            ["Example epsilon","1007","CR","1","true","2025"],
            ["Example eta","1008","CR","1","true","2025"],
            ["Example theta","1009","EN","1","true","2025"],
            ["Example iota","1010","DD","1","true","2025"],
        ]),IUCN_MANIFEST,authorized_storage=True)
        self.url=f"/v1/research/jobs/{self.job}"

    def screen(self,batch=None,headers=HEADER):
        return self.client.post(self.url+"/red-list-screen",headers=headers,json={"batch_id":batch or self.batch["id"]})

    def test_quality_and_scope(self):
        create_job(self.store,[row(90,"Example other","555")],key="other",query={**QUERY,"start_date":"2025-10-01"})
        r=self.client.get(self.url+"/quality",headers=HEADER)
        self.assertEqual(r.status_code,200,r.text);a=r.json()
        self.assertEqual(a["records"],13)
        self.assertEqual(a["distinct_reported_names"],9)
        self.assertEqual(a["records_without_reported_name"],1)
        self.assertEqual(a["records_without_reported_key"],2)
        self.assertEqual(a["names_by_reconciliation"],{"candidate":5,"missing_keys":1,"conflicting_keys":1,"conflicting_names":2})
        self.assertEqual(a["dominant_dataset_share"],1)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertNotIn("Example alpha",r.text)

    def test_match_partitions_no_inference(self):
        r=self.screen(); self.assertEqual(r.status_code,200,r.text);a=r.json();c=a["counts"]
        self.assertEqual(c["matched_names"],3);self.assertEqual(c["matched_records"],4)
        self.assertEqual(c["ambiguous_names"],1);self.assertEqual(c["unmatched_names"],1)
        self.assertEqual(c["ineligible_names"],4)
        self.assertEqual(c["threatened_candidate_names"],1)
        self.assertEqual(a["names_by_global_category"]["EN"],1)
        self.assertEqual(a["names_by_global_category"]["CR"],0)
        self.assertEqual(a["names_by_global_category"]["DD"],1)
        self.assertEqual(sum(a["records_by_global_category"].values()),c["matched_records"])
        self.assertEqual(sum(c[k] for k in ("matched_records","unmatched_records","ambiguous_records","ineligible_records","records_without_reported_name")),13)
        self.assertEqual(a["reference"]["sha256"],self.batch["sha256"])
        self.assertFalse(a["stored"]); self.assertNotIn("permission_reference",r.text)
        self.assertNotIn("Example alpha",r.text);self.iucn.lookup.assert_not_called()

    def test_authorized_only_and_unknown_batch(self):
        self.assertEqual(self.screen(headers={}).status_code,401)
        self.assertEqual(self.screen("missing").status_code,404)
        self.assertEqual(self.client.get(self.url+"/quality").status_code,401)
        self.assertEqual(self.client.post(self.url+"/red-list-screen",headers=HEADER,
            json={"batch_id":self.batch["id"],"species":"Example alpha"}).status_code,422)
        self.assertEqual(self.client.get("/v1/research/jobs/unknown/quality",headers=HEADER).status_code,404)

    def test_empty_job(self):
        empty=create_job(self.store,[],key="empty",query={**QUERY,"start_date":"2025-09-01"})
        a=self.client.get(f"/v1/research/jobs/{empty}/quality",headers=HEADER).json()
        self.assertEqual(a["records"],0);self.assertIsNone(a["dominant_dataset_share"])
        b=self.client.post(f"/v1/research/jobs/{empty}/red-list-screen",headers=HEADER,json={"batch_id":self.batch["id"]}).json()
        self.assertEqual(b["counts"]["distinct_reported_names"],0)

if __name__=="__main__":
    unittest.main()
