import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.dwca import normalize
from gaianet.settings import Settings
from gaianet.store import SCHEMA, Store

HEADER = {"Authorization": "Bearer fixture-token"}
QUERY = {"country": "IN", "start_date": "2025-11-01", "end_date": "2025-11-02"}
BASE = {
    "gbifID": "100", "scientificName": "Example species Author, 1900",
    "decimalLatitude": "17.4", "decimalLongitude": "78.4", "countryCode": "IN",
    "datasetKey": "fixture-dataset", "license": "CC0",
    "basisOfRecord": "HUMAN_OBSERVATION", "eventDate": "2025-11-01",
}


def row(identifier, name=None, key=None):
    return normalize({**BASE, "gbifID": str(identifier), "species": name, "speciesKey": key})


def create_job(store, rows, key="fixture-key", query=QUERY, complete=True):
    job, _ = store.reserve(query)
    store.transition(job["id"], ("submitting",), "importing", gbif_key=key,
                     doi="10.test/fixture")
    if complete:
        store.import_occurrences(store.get(job["id"]), rows, "f" * 64)
    return job["id"]


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.cfg = Settings(self.path, operator_token="fixture-token",
                            reference_access_enabled=True, reference_live_enabled=True)
        self.store = Store(self.path / "gaianet.sqlite3")
        self.iucn = Mock()
        self.iucn.lookup.return_value = {
            "provider": "iucn", "match_status": "matched", "release": "2026-1",
            "assessment": {"category_code": "EN"}, "stored": False,
        }
        self.client = self.enterContext(TestClient(create_app(self.cfg, iucn_client=self.iucn)))
        self.job = create_job(self.store, [
            row(1, "Example species", "101"), row(2, "Example species", "101"),
            row(3, "Conflicting species", "102"), row(4, "Conflicting species", "103"),
            row(5, "Other species", "104"), row(6, "Alias species", "104"),
            row(7, "Incomplete species", "105"), row(8, "Incomplete species", None),
            row(9, "Missing species", None), row(10), row(11, "Example sp. Author", "200"),
        ])
        self.url = f"/v1/research/jobs/{self.job}"

    def get_species(self, **params):
        return self.client.get(self.url + "/species", headers=HEADER, params=params)

    def request_evidence(self, name, headers=HEADER):
        return self.client.post(self.url + "/iucn-evidence", headers=headers,
                                json={"scientific_name": name})

    def test_species_metadata_not_guessed(self):
        self.assertIsNone(row(1)["reported_species"])
        self.assertIsNone(row(1, "Example species", "-1")["reported_species_key"])
        self.assertIsNone(row(1, "Example species", "9" * 20)["reported_species_key"])
        self.assertEqual(row(1, "EXAMPLE species", "001")["reported_species"], "Example species")
        self.assertEqual(row(1, "Example species", "001")["reported_species_key"], "1")

    def test_inventory_conflicts_counts_and_pagination(self):
        response = self.get_species()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        body = response.json()
        self.assertEqual(body["records"], 11)
        self.assertEqual(body["records_without_reported_species"], 2)
        self.assertEqual(body["distinct_reported_names"], 6)
        candidates = {item["scientific_name"]: item for item in body["species"]}
        self.assertEqual(candidates["Example species"]["records"], 2)
        self.assertEqual(candidates["Example species"]["gbif_species_key"], "101")
        self.assertEqual(candidates["Conflicting species"]["reconciliation_status"], "conflicting_keys")
        self.assertEqual(candidates["Alias species"]["reconciliation_status"], "conflicting_names")
        self.assertEqual(candidates["Other species"]["reconciliation_status"], "conflicting_names")
        self.assertEqual(candidates["Incomplete species"]["reconciliation_status"], "missing_keys")
        self.assertEqual(candidates["Missing species"]["reconciliation_status"], "missing_keys")
        self.assertEqual(self.get_species(limit=1, offset=1).json()["species"], body["species"][1:2])
        self.assertEqual(self.get_species(limit=101).status_code, 422)
        self.assertNotIn("latitude", json.dumps(body))
        self.iucn.lookup.assert_not_called()

    def test_jobs_do_not_mix_taxonomy(self):
        create_job(self.store, [row(1, "Example species", "990")], key="other-key",
                   query={**QUERY, "start_date": "2025-10-01"})
        result = self.request_evidence("Example species")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["species"]["gbif_species_key"], "101")

    def test_evidence_one_lookup_and_provenance(self):
        response = self.request_evidence("Example species")
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["crosswalk_status"], "exact_name_candidate")
        self.assertEqual(result["gbif"]["doi"], "10.test/fixture")
        self.assertEqual(result["gbif"]["archive_sha256"], "f" * 64)
        self.assertEqual(result["iucn"]["assessment"]["category_code"], "EN")
        self.assertFalse(result["stored"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.iucn.lookup.assert_called_once_with("Example species")
        self.assertEqual(Store(self.path / "gaianet.sqlite3").get(self.job)["imported"], 11)
        with sqlite3.connect(self.path / "references.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM assessments").fetchone()[0], 0)

    def test_no_evidence_for_incomplete_ambiguous_missing_or_invalid(self):
        for name in ("Conflicting species", "Alias species", "Incomplete species",
                     "Missing species", "Absent species"):
            self.assertEqual(self.request_evidence(name).status_code, 409, name)
        self.assertEqual(self.request_evidence("Example species Author").status_code, 422)
        self.iucn.lookup.assert_not_called()

    def test_unmatched_assessment_not_inferred(self):
        self.iucn.lookup.return_value = {"match_status": "not_found", "assessment": None, "stored": False}
        response = self.request_evidence("Example species")
        self.assertEqual(response.json()["crosswalk_status"], "not_found")
        self.assertIsNone(response.json()["iucn"]["assessment"])

    def test_requires_authorization_and_imported_job(self):
        self.assertEqual(self.client.get(self.url + "/species").status_code, 401)
        self.assertEqual(self.request_evidence("Example species", headers={}).status_code, 401)
        self.assertEqual(self.client.get("/v1/research/jobs/missing/species", headers=HEADER).status_code, 404)
        job = create_job(self.store, [], key="pending", query={**QUERY, "start_date": "2025-09-01"},
                         complete=False)
        self.assertEqual(self.client.get(f"/v1/research/jobs/{job}/species", headers=HEADER).status_code, 409)
        self.iucn.lookup.assert_not_called()

    def test_live_switch_and_reference_switch(self):
        disabled = Settings(self.path, operator_token="fixture-token", reference_access_enabled=True)
        with TestClient(create_app(disabled, iucn_client=self.iucn)) as client:
            self.assertEqual(client.get(self.url + "/species", headers=HEADER).status_code, 200)
            self.assertEqual(client.post(self.url + "/iucn-evidence", headers=HEADER,
                                         json={"scientific_name": "Example species"}).status_code, 503)
        with TestClient(create_app(Settings(self.path))) as client:
            self.assertEqual(client.get(self.url + "/species", headers=HEADER).status_code, 503)
        self.iucn.lookup.assert_not_called()

    def test_candidate_imports_exact_job_scope_and_pagination(self):
        second = create_job(self.store, [row(1, "Example species", "990")],
                            key="candidate-other", query={**QUERY, "start_date": "2025-10-01"})
        create_job(self.store, [row(1, "Another species", "101")],
                   key="candidate-unrelated", query={**QUERY, "start_date": "2025-09-01"})
        create_job(self.store, [], key="candidate-pending",
                   query={**QUERY, "start_date": "2025-08-01"}, complete=False)
        url = "/v1/research/species-candidate"
        def lookup(name, **params):
            return self.client.post(url, headers=HEADER, json={"scientific_name": name}, params=params)
        first = lookup("EXAMPLE SPECIES", limit=1)
        self.assertEqual(first.status_code, 200, first.text)
        body = first.json()
        self.assertEqual(body["scientific_name"], "Example species")
        self.assertEqual(body["total_matching_jobs"], 2)
        self.assertEqual(body["next_offset"], 1)
        page2 = lookup("Example species", limit=1, offset=1).json()
        self.assertIsNone(page2["next_offset"])
        matches = {item["gbif"]["id"]: item for item in body["matches"] + page2["matches"]}
        self.assertEqual(set(matches), {self.job, second})
        self.assertEqual(matches[self.job]["species"]["records"], 2)
        self.assertEqual(matches[second]["species"]["gbif_species_key"], "990")
        self.assertEqual(matches[self.job]["gbif"]["doi"], "10.test/fixture")
        self.assertEqual(first.headers["Cache-Control"], "no-store")
        for term in ("latitude", "longitude", "geometry", "gbif_id", "download_link", "fingerprint"):
            self.assertNotIn(term, first.text)
        self.assertEqual(lookup("Absent species").json()["matches"], [])
        self.assertEqual(lookup("Conflicting species").json()["matches"][0]["species"]["reconciliation_status"], "conflicting_keys")
        self.assertEqual(lookup("Other species").json()["matches"][0]["species"]["reconciliation_status"], "conflicting_names")
        self.assertEqual(lookup("Missing species").json()["matches"][0]["species"]["reconciliation_status"], "missing_keys")
        self.iucn.lookup.assert_not_called()

    def test_candidate_guard_and_independent_iucn(self):
        url = "/v1/research/species-candidate"
        name = {"scientific_name": "Absent species"}
        self.assertEqual(self.client.post(url, json=name).status_code, 401)
        self.assertEqual(self.client.post(url, headers=HEADER, json={"scientific_name": "bad name extra"}).status_code, 422)
        self.assertEqual(self.client.post(url, headers=HEADER, json=name, params={"limit":101}).status_code, 422)
        self.assertEqual(self.client.post(url, headers=HEADER, json=name).json()["total_matching_jobs"], 0)
        self.iucn.lookup.assert_not_called()
        response = self.client.post("/v1/reference/iucn/live-lookup", headers=HEADER, json=name)
        self.assertEqual(response.status_code, 200)
        self.iucn.lookup.assert_called_once_with("Absent species")

    def test_legacy_database_is_additive_and_export_unchanged(self):
        path = self.path / "legacy.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript(SCHEMA)
            db.execute("""INSERT INTO jobs(id,fingerprint,query_json,state,gbif_key,doi,created_at,updated_at)
                VALUES ('legacy','old','{}','imported','old-key','10.test/old','old','old')""")
            db.execute("""INSERT INTO occurrences VALUES
                ('old-key','1','Example species',17,78,'2025-11-01','IN','dataset','CC0','HUMAN_OBSERVATION')""")
        store = Store(path)
        from gaianet.evidence import inventory
        result = inventory(store, "legacy", 25, 0)
        self.assertEqual(result["records_without_reported_species"], 1)
        self.assertEqual(result["species"], [])
        data = list(store.export_rows("legacy"))[0]
        self.assertNotIn("reported_species", data)
        self.assertNotIn("reported_species_key", data)
        self.assertEqual(data["scientific_name"], "Example species")
        Store(path)  # migration is idempotent


if __name__ == "__main__":
    unittest.main()
