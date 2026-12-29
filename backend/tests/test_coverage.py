import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from shapely.geometry import box

from gaianet.api import create_app
from gaianet.coverage import CoverageError, classify_chunks, coverage, usable_polygon
from gaianet.dwca import normalize
from gaianet.reference_data import ReferenceStore
from gaianet.settings import Settings
from gaianet.store import Store
from test_evidence import BASE, HEADER, QUERY, create_job
from test_reference_data import PP_MANIFEST, IUCN_MANIFEST, iucn_fixture

NAMES = ("Example alpha","Example beta","Example gamma")


def occurrence(i,x,y):
    return normalize({**BASE,"gbifID":str(i),"decimalLongitude":str(x),"decimalLatitude":str(y),
                      "species":NAMES[i%3],"speciesKey":str(100+i%3)})


def polygon(x0,y0,x1,y1):
    return {"type":"Polygon","coordinates":[[[x0,y0],[x1,y0],[x1,y1],[x0,y1],[x0,y0]]]}


def feature(i,geometry,kind="PA",status="Designated",country="IND"):
    return {"type":"Feature","geometry":geometry,"properties":{
        "SITE_ID":i,"SITE_PID":"private-parcel-"+str(i),"NAME":"private site "+str(i),
        "SITE_TYPE":kind,"STATUS":status,"ISO3":country}}


def fixture_file(path,features):
    path.write_text(json.dumps({"type":"FeatureCollection","features":features}),encoding="utf-8")
    return path


class CoverageTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.store=Store(self.path/"gaianet.sqlite3")
        self.refs=ReferenceStore(self.path/"references.sqlite3")
        self.gbif,self.iucn,self.pp=Mock(),Mock(),Mock()
        self.client=self.enterContext(TestClient(create_app(
            Settings(self.path,operator_token="fixture-token",reference_access_enabled=True),
            client=self.gbif,iucn_client=self.iucn,protected_client=self.pp)))
        hole=polygon(0,0,5,5)
        hole["coordinates"].append(polygon(1,1,2,2)["coordinates"][0])
        multi={"type":"MultiPolygon","coordinates":[polygon(10,10,11,11)["coordinates"],
                                                       polygon(12,12,13,13)["coordinates"]]}
        invalid={"type":"Polygon","coordinates":[[[20,20],[21,21],[20,21],[21,20],[20,20]]]}
        self.batch=self.import_batch([
            feature(1,hole),
            feature(2,polygon(2,2,4,4)), # overlap with PA
            feature(3,polygon(3,3,7,7),"OECM","Established"),
            feature(4,multi),
            feature(5,polygon(7,7,9,9),status="Proposed"),
            feature(6,{"type":"Point","coordinates":[8,8]}),
            feature(7,None),
            feature(8,invalid),
            feature(9,polygon(-170,20,170,25)), # ambiguous wide component
            feature(10,polygon(7,7,9,9),country="NPL"),
            feature(11,polygon(7,7,9,9),status="Not Reported"),
        ])
        coords=[(.54321,.5),(1.5,1.5),(1,1.5),(3.5,3.5),(6,6),(8,8),(10.5,10.5),(12.5,12.5),(180,0),(3.5,3.5)]
        self.job=create_job(self.store,[occurrence(i+1,x,y) for i,(x,y) in enumerate(coords)])
        self.url=f"/v1/research/jobs/{self.job}/conservation-coverage"

    def import_batch(self,features):
        return self.refs.import_file(fixture_file(self.path/"test.geojson",features),
            PP_MANIFEST,authorized_storage=True)

    def run_screen(self,batch=None,headers=HEADER):
        return self.client.post(self.url,headers=headers,json={"batch_id":batch or self.batch["id"]})

    def test_exact_intersections_hole_boundary_multipolygon_and_overlaps(self):
        r=self.run_screen()
        self.assertEqual(r.status_code,200,r.text)
        body=r.json();a=body["analysis"]
        self.assertEqual(body["mode"],"authorized_snapshot")
        self.assertEqual(body["country_iso3"],"IND")
        self.assertEqual(a["records"],10)
        self.assertEqual(a["evaluated_records"],9)
        self.assertEqual(a["pa_match_only"],4)
        self.assertEqual(a["oecm_match_only"],1)
        self.assertEqual(a["both_match"],2)
        self.assertEqual(a["no_match_in_usable_snapshot"],2)
        self.assertEqual(a["not_evaluated"],1)
        self.assertEqual(a["matched_any"],7)
        self.assertAlmostEqual(a["matched_share_of_evaluated"],7/9,places=6)
        self.assertEqual(a["evaluated_site_types"],["PA","OECM"])
        self.assertEqual(body["gbif"]["doi"],"10.test/fixture")
        self.assertEqual(body["reference"]["sha256"],self.batch["sha256"])
        self.assertFalse(body["stored"])
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertEqual(body["geometry_quality"]["PA"],{"parcels":9,"usable_polygons":3,
            "excluded_status":2,"point_only":1,"missing_geometry":1,"invalid_topology":1,"unsupported_extent":1})
        self.assertEqual(body["geometry_quality"]["OECM"]["usable_polygons"],1)
        for private in ("0.54321","private-parcel","private site","geometry_json","coordinates","permission_reference","gbif_id"):
            self.assertNotIn(private,r.text)
        self.gbif.status.assert_not_called();self.iucn.lookup.assert_not_called();self.pp.lookup.assert_not_called()

    def test_missing_or_unsuitable_boundaries_are_not_zero_coverage(self):
        for batch in (self.import_batch([feature(30,{"type":"Point","coordinates":[0,0]})]),
                      self.import_batch([feature(31,polygon(0,0,1,1),country="NPL")]),
                      self.import_batch([feature(32,polygon(0,0,1,1),status="Proposed")])):
            r=self.run_screen(batch["id"])
            self.assertEqual(r.status_code,409,r.text)
            self.assertNotIn("analysis",r.json())
        self.assertEqual(self.run_screen("no-such-batch").status_code,404)
        iucn=self.refs.import_file(iucn_fixture(self.path/"test.csv"),IUCN_MANIFEST,authorized_storage=True)
        self.assertEqual(self.run_screen(iucn["id"]).status_code,404)

    def test_absent_oecm_type_explicitly_unavailable(self):
        b=self.import_batch([feature(40,polygon(0,0,5,5))])
        a=self.run_screen(b["id"]).json()["analysis"]
        self.assertEqual(a["evaluated_site_types"],["PA"])
        self.assertEqual(a["oecm_match_only"],0)
        self.assertEqual(a["both_match"],0)

    def test_job_guard_auth_and_no_subsets(self):
        self.assertEqual(self.run_screen(headers={}).status_code,401)
        self.assertEqual(self.client.post(self.url,headers=HEADER,json={"batch_id":self.batch["id"],"scientific_name":"Example alpha"}).status_code,422)
        unknown=self.client.post("/v1/research/jobs/not-a-job/conservation-coverage",headers=HEADER,json={"batch_id":self.batch["id"]})
        self.assertEqual(unknown.status_code,404)
        pending=create_job(self.store,[],key="pending",query={**QUERY,"start_date":"2025-09-01"},complete=False)
        r=self.client.post(f"/v1/research/jobs/{pending}/conservation-coverage",headers=HEADER,json={"batch_id":self.batch["id"]})
        self.assertEqual(r.status_code,409)
        with TestClient(create_app(Settings(self.path))) as c:
            self.assertEqual(c.post(self.url,headers=HEADER,json={"batch_id":self.batch["id"]}).status_code,503)

    def test_demo_isolated_no_source_or_real_job(self):
        r=self.client.get("/v1/research/conservation/demo",headers=HEADER)
        self.assertEqual(r.status_code,200,r.text)
        result=r.json();self.assertEqual(result["mode"],"synthetic_demo")
        self.assertIsNone(result["gbif"]);self.assertIsNone(result["reference"])
        self.assertEqual(result["analysis"]["records"],8)
        self.assertEqual(result["analysis"]["matched_any"],7)
        self.assertEqual(result["analysis"]["matched_share_of_evaluated"],.875)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertEqual(self.client.get("/v1/research/conservation/demo").status_code,401)
        self.assertEqual(len(self.refs.list()),1)
        self.iucn.lookup.assert_not_called();self.pp.lookup.assert_not_called()
        self.assertIn("Try synthetic demo",self.client.get("/research/atlas").text)

    def test_bounds_and_limits(self):
        split={"type":"MultiPolygon","coordinates":[polygon(179,1,180,2)["coordinates"],
                                                      polygon(-180,1,-179,2)["coordinates"]]}
        geom,problem=usable_polygon(json.dumps(split))
        self.assertIsNone(problem);self.assertTrue(geom.is_valid)
        self.assertEqual(usable_polygon(json.dumps(polygon(-179,1,179,2)))[1],"unsupported_extent")
        self.assertEqual(usable_polygon(json.dumps(polygon(0,89,1,90)))[1],"unsupported_extent")
        a=classify_chunks([[(180,1),(-180,1),(0,90),(0,-90),(float("nan"),0)]],{"PA":[box(0,0,1,1)],"OECM":[]})
        self.assertEqual(a["not_evaluated"],5);self.assertIsNone(a["matched_share_of_evaluated"])
        for name in ("MAX_PARCELS","MAX_VERTICES","MAX_RECORDS"):
            with patch("gaianet.coverage."+name,1):
                self.assertEqual(self.run_screen().status_code,422)


if __name__=="__main__":
    unittest.main()
