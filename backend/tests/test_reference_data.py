import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.reference_data import ReferenceError, ReferenceStore
from gaianet.reference_live import IUCNClient, ProtectedPlanetClient
from gaianet.reference_models import ReferenceManifest
from gaianet.settings import Settings

AUTH = {"Authorization": "Bearer internal-test-token"}
SPECIES = "Exemplaria ficta"
IUCN_MANIFEST = ReferenceManifest(provider="iucn", release="2026-1",
    citation="Synthetic reference fixture; not IUCN data", permission_reference="test only")
PP_MANIFEST = ReferenceManifest(provider="protected-planet", release="2026-12",
    citation="Synthetic protected area fixture; not Protected Planet data", permission_reference="test only")


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)
    return path


def iucn_fixture(path, rows=None):
    return write_csv(path, ["scientific_name","assessment_id","category_code","scope_code","latest","year_published"],
        rows or [[SPECIES,"90001","EN","1","true","2025"],
                 [SPECIES,"90001","EN","1","true","2025"],
                 [SPECIES,"90002","LC","2","true","2025"],
                 [SPECIES,"90003","VU","1","false","2020"],
                 [SPECIES,"90004","UNKNOWN","1","true","2025"]])


def pp_fixture(path, rows=None):
    return write_csv(path, ["SITE_ID","SITE_PID","NAME_ENG","SITE_TYPE","ISO3","STATUS","IUCN_CAT","REP_AREA"],
        rows or [[101,"101_1","Synthetic site","PA","IND;NPL","Designated","II",5.0],
                 [101,"101_2","Synthetic site","PA","IND","Designated","II",6.0],
                 [102,"102","Synthetic OECM","OECM","IND","Established","Not Applicable",7.0],
                 [102,"102","Synthetic OECM","OECM","IND","Established","Not Applicable",7.0],
                 [103,"103","Invalid synthetic site","PA","IND","Designated","II",-7.0]])


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = ReferenceStore(self.dir / "references.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_permission_required(self):
        with self.assertRaises(ReferenceError):
            self.store.import_file(iucn_fixture(self.dir / "assessments.csv"), IUCN_MANIFEST, authorized_storage=False)
        self.assertEqual(self.store.list(), [])

    def test_iucn_idempotent_and_global_only(self):
        file = iucn_fixture(self.dir / "assessments.csv")
        batch = self.store.import_file(file, IUCN_MANIFEST, authorized_storage=True)
        again = self.store.import_file(file, IUCN_MANIFEST, authorized_storage=True)
        self.assertEqual(batch["id"], again["id"])
        self.assertEqual((batch["imported"],batch["rejected"],batch["duplicates"]), (3,1,1))
        self.assertEqual(len(batch["sha256"]),64)
        self.assertNotIn("permission_reference", batch)
        match = self.store.species(batch["id"], SPECIES.lower())
        self.assertEqual(match["match_status"],"matched")
        self.assertEqual(match["assessment"]["category_code"],"EN")

    def test_no_global_or_ambiguous_not_inferred(self):
        file = iucn_fixture(self.dir / "assessments.csv", [
            [SPECIES,"90001","EN","2","true","2025"],
            ["Exemplaria altera","90002","VU","1","true","2024"],
            ["Exemplaria altera","90003","EN","1","true","2025"]])
        batch = self.store.import_file(file,IUCN_MANIFEST,authorized_storage=True)
        missing = self.store.species(batch["id"], SPECIES)
        ambiguous = self.store.species(batch["id"], "Exemplaria altera")
        self.assertEqual(missing["match_status"],"not_found")
        self.assertIsNone(missing["assessment"])
        self.assertEqual(ambiguous["match_status"],"ambiguous")
        self.assertIsNone(ambiguous["assessment"])

    def test_conflicting_duplicate_rolls_back(self):
        file = iucn_fixture(self.dir / "assessments.csv", [
            [SPECIES,"90001","EN","1","true","2025"],
            [SPECIES,"90001","VU","1","true","2025"]])
        with self.assertRaises(ReferenceError):
            self.store.import_file(file,IUCN_MANIFEST,authorized_storage=True)
        self.assertEqual(self.store.list(), [])

    def test_bad_schema_rolls_back(self):
        file = write_csv(self.dir / "bad.csv", ["name"], [[SPECIES]])
        with self.assertRaises(ReferenceError):
            self.store.import_file(file,IUCN_MANIFEST,authorized_storage=True)
        self.assertEqual(self.store.list(), [])

    def test_pa_oecm_parcels_and_shared_country(self):
        batch = self.store.import_file(pp_fixture(self.dir / "sites.csv"),PP_MANIFEST,authorized_storage=True)
        self.assertEqual((batch["imported"],batch["rejected"],batch["duplicates"]), (3,1,1))
        summary = self.store.country_summary(batch["id"], "IND")
        by_type = {row["site_type"]:row for row in summary["groups"]}
        self.assertEqual((by_type["PA"]["sites"],by_type["PA"]["parcels"]), (1,2))
        self.assertEqual((by_type["OECM"]["sites"],by_type["OECM"]["parcels"]), (1,1))
        self.assertEqual(self.store.country_summary(batch["id"], "NPL")["groups"][0]["parcels"],1)
        self.assertNotIn("reported_area_km2", json.dumps(summary))

    def test_legacy_requires_explicit_site_type(self):
        file = write_csv(self.dir / "legacy.csv",
            ["WDPAID","WDPA_PID","NAME","ISO3","STATUS","IUCN_CAT","REP_AREA"],
            [[101,"101","Synthetic historic site","IND","Designated","II",5]])
        with self.assertRaises(ReferenceError):
            self.store.import_file(file,PP_MANIFEST,authorized_storage=True)
        manifest = PP_MANIFEST.model_copy(update={"legacy_site_type":"PA"})
        self.assertEqual(self.store.import_file(file,manifest,authorized_storage=True)["imported"],1)

    def test_geojson_point_and_polygon_distinguished(self):
        file = self.dir / "sites.geojson"
        props = lambda i: {"SITE_ID":i,"SITE_PID":str(i),"NAME":"Synthetic site","SITE_TYPE":"PA","ISO3":"IND"}
        file.write_text(json.dumps({"type":"FeatureCollection","features":[
            {"type":"Feature","properties":props(1),"geometry":{"type":"Point","coordinates":[1,2]}},
            {"type":"Feature","properties":props(2),"geometry":{"type":"Polygon","coordinates":[[[0,0],[1,0],[0,1],[0,0]]]}},
            {"type":"Feature","properties":props(3),"geometry":{"type":"Point","coordinates":[1000,2]}}
        ]}))
        batch = self.store.import_file(file,PP_MANIFEST,authorized_storage=True)
        self.assertEqual((batch["imported"],batch["rejected"]),(2,1))
        row = self.store.country_summary(batch["id"],"IND")["groups"][0]
        self.assertEqual(row["polygon_features"],1)

    def test_local_api_guard_and_no_cache(self):
        batch = self.store.import_file(iucn_fixture(self.dir / "assessments.csv"),
                                       IUCN_MANIFEST,authorized_storage=True)
        with TestClient(create_app(Settings(self.dir,operator_token="internal-test-token",reference_access_enabled=True))) as api:
            path = "/v1/reference/iucn/assessment"
            params = {"batch_id":batch["id"],"scientific_name":SPECIES}
            self.assertEqual(api.get(path,params=params).status_code,401)
            result = api.get(path,params=params,headers=AUTH)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.headers["Cache-Control"],"no-store")
            self.assertEqual(result.json()["assessment"]["category_code"],"EN")
            self.assertEqual(api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES},headers=AUTH).status_code,503)
        with TestClient(create_app(Settings(self.dir))) as api:
            self.assertEqual(api.get("/v1/reference/batches").status_code,503)


class LiveReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.calls = []
        self.iucn_mode = "normal"
        self.cfg = Settings(self.dir,operator_token="internal-test-token",reference_access_enabled=True,
                            reference_live_enabled=True)
        self.iucn = IUCNClient("synthetic-iucn-token",httpx.MockTransport(self.upstream),interval=0)
        self.pp = ProtectedPlanetClient("synthetic-pp-token",httpx.MockTransport(self.upstream),interval=0)
        self.api = TestClient(create_app(self.cfg, iucn_client=self.iucn, protected_client=self.pp))
        self.api.__enter__()

    def tearDown(self):
        self.api.__exit__(None,None,None)
        self.tmp.cleanup()

    def upstream(self, request):
        self.calls.append((request.url.host,request.url.path,dict(request.url.params)))
        self.assertNotIn("token", request.url.params)
        if request.url.host == "api.iucnredlist.org":
            self.assertEqual(request.headers["Authorization"],"Bearer synthetic-iucn-token")
            if request.url.path.endswith("red_list_version"):
                return httpx.Response(200,json={"red_list_version":"2026-1"})
            if self.iucn_mode == "rate":
                return httpx.Response(429,json={"secret":"do not echo"})
            if self.iucn_mode == "redirect":
                return httpx.Response(302,headers={"Location":"https://example.invalid"})
            if self.iucn_mode == "malformed":
                return httpx.Response(200,json={"other":[]})
            self.assertEqual(request.url.params["genus_name"], "Exemplaria")
            self.assertEqual(request.url.params["species_name"], "ficta")
            assessment = {"latest":True,"assessment_id":90001,"taxon_scientific_name":SPECIES,
                          "year_published":"2025","red_list_category_code":"EN","scopes":[{"code":"1"}]}
            if self.iucn_mode == "regional":
                assessment["scopes"] = [{"code":"2"}]
            return httpx.Response(200,json={"assessments":[assessment]})
        self.assertEqual(request.url.host,"api.protectedplanet.net")
        self.assertEqual(request.headers["Authorization"],"Bearer synthetic-pp-token")
        self.assertEqual(request.url.params["with_geometry"],"false")
        return httpx.Response(200,json={"protected_area":{"site_id":101,"site_type":"oecm",
            "name_english":"Synthetic site","countries":[{"iso_3":"IND"}],
            "iucn_category":{"name":"Not Applicable"},"legal_status":{"name":"Established"},
            "geometry":{"type":"Point","coordinates":[1,2]}}})

    def test_live_iucn_version_and_no_cache(self):
        result = self.api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES},headers=AUTH)
        self.assertEqual(result.status_code,200,result.text)
        body = result.json()
        self.assertEqual(body["assessment"]["category_code"],"EN")
        self.assertEqual(body["release"],"2026-1")
        self.assertFalse(body["stored"])
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.api.get("/v1/reference/batches",headers=AUTH).json(),[])

    def test_live_regional_not_used_for_global(self):
        self.iucn_mode = "regional"
        result = self.api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES},headers=AUTH)
        self.assertEqual(result.json()["match_status"],"not_found")
        self.assertIsNone(result.json()["assessment"])

    def test_live_site_lookup_does_not_leak_geometry(self):
        result = self.api.post("/v1/reference/protected-areas/live-lookup",json={"site_id":101},headers=AUTH)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["site"]["site_type"],"OECM")
        self.assertNotIn("coordinates",result.text)
        self.assertEqual(len(self.calls),1)

    def test_live_rate_limit_and_no_retry(self):
        self.iucn_mode = "rate"
        result = self.api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES},headers=AUTH)
        self.assertEqual(result.status_code,429)
        self.assertNotIn("do not echo",result.text)
        self.assertEqual(len(self.calls),2)

    def test_redirect_not_followed(self):
        self.iucn_mode = "redirect"
        result = self.api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES},headers=AUTH)
        self.assertEqual(result.status_code,502)
        self.assertEqual(len(self.calls),2)

    def test_malformed_not_misreported_as_missing(self):
        self.iucn_mode = "malformed"
        result = self.api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES},headers=AUTH)
        self.assertEqual(result.status_code,502)

    def test_live_no_operator_token_no_calls(self):
        result = self.api.post("/v1/reference/iucn/live-lookup",json={"scientific_name":SPECIES})
        self.assertEqual(result.status_code,401)
        self.assertEqual(self.calls,[])


if __name__ == "__main__":
    unittest.main()
