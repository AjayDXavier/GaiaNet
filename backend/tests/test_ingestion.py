import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.gbif import GBIFClient, GBIFError, check_download_url, define_gbif_query_predicate
from gaianet.models import GBIFQuery
from gaianet.settings import Settings

KEY = "0001234-260101123456789"
DOI = "10.test/demo-fixture"
DL = "https://api.gbif.org/occurrence/download/request/" + KEY + ".zip"
REDIRECT_DL = "https://occurrence-download.gbif.org/occurrence/download/request/" + KEY + ".zip"
QUERY = {"country": "IN", "start_date": "2025-11-01", "end_date": "2025-11-07"}
HEADER = {"Authorization": "Bearer test-only-token"}
COLUMNS = ["gbifID", "scientificName", "decimalLatitude", "decimalLongitude", "datasetKey",
           "license", "basisOfRecord", "eventDate", "countryCode", "occurrenceStatus"]


def fixture_zip(invalid=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if invalid:
            archive.writestr("wrong.txt", "invalid")
        else:
            stream = io.StringIO()
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(COLUMNS)
            row = ["1001", "Example species (synthetic)", "17.4", "78.4", "test-dataset", "CC0",
                   "HUMAN_OBSERVATION", "2025-11-05", "IN", "PRESENT"]
            writer.writerow(row)
            writer.writerow(row)    # duplicate id
            writer.writerow(["1002", *row[1:2], "999", *row[3:]])  # bad latitude
            writer.writerow(["1003", *row[1:-1], "ABSENT"])
            writer.writerow(["1004", *row[1:]])  # second distinct record
            archive.writestr("occurrence.txt", stream.getvalue())
    return buf.getvalue()


class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.calls = []
        self.status = "SUCCEEDED"
        self.archive = fixture_zip()
        self.redirect_target = None
        self.settings = Settings(self.dir, True, "test-only-token", "fake-user", "fake-password")
        self.gbif = GBIFClient("fake-user", "fake-password", transport=httpx.MockTransport(self.upstream))
        self.client = TestClient(create_app(self.settings, self.gbif))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def upstream(self, request):
        self.calls.append((request.method, str(request.url)))
        if request.method == "POST" and request.url.path.endswith("/request"):
            body = json.loads(request.content)
            self.assertEqual(body["format"], "DWCA")
            self.assertFalse(body["sendNotification"])
            return httpx.Response(201, text=KEY)
        if request.url.path.endswith(KEY):
            return httpx.Response(200, json={"key": KEY, "status": self.status, "doi": DOI, "downloadLink": DL})
        if str(request.url) == DL:
            self.assertNotIn("authorization", request.headers)
            if self.redirect_target:
                return httpx.Response(302, headers={"location": self.redirect_target})
            return httpx.Response(200, content=self.archive)
        if str(request.url) == REDIRECT_DL:
            self.assertNotIn("authorization", request.headers)
            return httpx.Response(200, content=self.archive)
        return httpx.Response(404)

    def submit(self):
        response = self.client.post("/v1/ingestion/gbif/jobs", json=QUERY, headers=HEADER)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def ready(self):
        job = self.submit()
        response = self.client.post(f"/v1/ingestion/jobs/{job['id']}/refresh", headers=HEADER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["state"], "ready")
        return job["id"]

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["service"], "gaianet-ingestor")
        self.assertEqual(self.calls, [])

    def test_preview_no_network(self):
        response = self.client.post("/v1/ingestion/gbif/preview", json=QUERY)
        self.assertEqual(response.status_code, 200, response.text)
        predicates = response.json()["download_request"]["predicate"]["predicates"]
        self.assertTrue(any(p["key"] == "HAS_COORDINATE" for p in predicates))
        self.assertFalse(any(p["type"] == "within" for p in predicates))
        self.assertEqual(self.calls, [])

    def test_bad_query_is_rejected(self):
        response = self.client.post("/v1/ingestion/gbif/preview",
                                    json={**QUERY, "end_date": "2025-10-01"})
        self.assertEqual(response.status_code, 422)

    def test_operator_credential_required(self):
        response = self.client.post("/v1/ingestion/gbif/jobs", json=QUERY)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.calls, [])

    def test_disabled_by_default(self):
        with TestClient(create_app(Settings(self.dir / "disabled"))) as disabled:
            response = disabled.post("/v1/ingestion/gbif/jobs", json=QUERY)
            self.assertEqual(response.status_code, 503)

    def test_submit_is_idempotent(self):
        first = self.submit()
        second = self.submit()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(first["state"], "submitted")

    def test_running_then_complete(self):
        self.status = "RUNNING"
        job_id = self.submit()["id"]
        response = self.client.post(f"/v1/ingestion/jobs/{job_id}/refresh", headers=HEADER)
        self.assertEqual(response.json()["state"], "processing")
        self.status = "SUCCEEDED"
        response = self.client.post(f"/v1/ingestion/jobs/{job_id}/refresh", headers=HEADER)
        self.assertEqual(response.json()["state"], "ready")

    def test_import_before_ready_is_rejected(self):
        job_id = self.submit()["id"]
        response = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(response.status_code, 409)

    def test_end_to_end_import_summary_and_retry(self):
        job_id = self.ready()
        result = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(result.status_code, 200, result.text)
        job = result.json()
        self.assertEqual((job["state"], job["imported"], job["rejected"], job["duplicates"]),
                         ("imported", 2, 2, 1))
        self.assertEqual(job["doi"], DOI)
        self.assertEqual(len(job["archive_sha256"]), 64)
        repeat = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(repeat.json()["imported"], 2)
        self.assertEqual(len(self.calls), 3)
        summary = self.client.get("/v1/observations/summary", headers=HEADER).json()
        self.assertEqual(summary["distinct_occurrence_records"], 2)
        self.assertNotIn("latitude", json.dumps(summary))
        self.assertIn("not population counts", summary["interpretation"])

    def test_completed_archive_redirect_imports_without_authentication(self):
        self.redirect_target = REDIRECT_DL
        job_id = self.ready()
        result = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["state"], "imported")
        self.assertEqual(result.json()["imported"], 2)
        self.assertEqual(self.calls[-2:], [("GET", DL), ("GET", REDIRECT_DL)])
        self.assertTrue((self.dir / "raw" / (KEY + ".zip")).exists())

    def test_redirect_rejection_preserves_job_for_retry(self):
        self.redirect_target = "https://occurrence-download.gbif.org.example.invalid/archive.zip"
        job_id = self.ready()
        result = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(result.status_code, 502)
        self.assertEqual(self.calls[-1], ("GET", DL))
        job = self.client.get(f"/v1/ingestion/jobs/{job_id}", headers=HEADER).json()
        self.assertEqual(job["state"], "ready")
        self.assertEqual(job["imported"], 0)
        self.redirect_target = REDIRECT_DL
        retry = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json()["state"], "imported")
        self.assertEqual(retry.json()["id"], job_id)
        self.assertEqual(sum(method == "POST" for method, _ in self.calls), 1)

    def test_download_host_exact_https_only(self):
        check_download_url(REDIRECT_DL)
        check_download_url("https://occurrence-download.gbif.org:443/archive.zip")
        for url in (
            "http://occurrence-download.gbif.org/archive.zip",
            "https://occurrence-download.gbif.org:8443/archive.zip",
            "https://occurrence-download.gbif.org.example.invalid/archive.zip",
            "https://unapproved.gbif.org/archive.zip",
            "https://occurrence-download.gbif.org@example.invalid/archive.zip",
            "https://user:password@occurrence-download.gbif.org/archive.zip",
        ):
            with self.subTest(url=url), self.assertRaises(GBIFError):
                check_download_url(url)

    def test_bad_archive_is_retryable_and_atomic(self):
        job_id = self.ready()
        self.archive = fixture_zip(invalid=True)
        result = self.client.post(f"/v1/ingestion/jobs/{job_id}/import", headers=HEADER)
        self.assertEqual(result.status_code, 502)
        job = self.client.get(f"/v1/ingestion/jobs/{job_id}", headers=HEADER).json()
        self.assertEqual(job["state"], "ready")
        self.assertEqual(self.client.get("/v1/observations/summary", headers=HEADER).json()["distinct_occurrence_records"], 0)

    def test_external_redirect_refused(self):
        def redirect(req):
            return httpx.Response(302, headers={"location": "https://example.invalid/archive.zip"})
        client = GBIFClient(transport=httpx.MockTransport(redirect))
        try:
            with self.assertRaises(GBIFError):
                client.download(DL, self.dir / "test.zip", 1000)
            self.assertFalse((self.dir / "test.zip").exists())
        finally:
            client.close()

    def test_archive_size_limit(self):
        with self.assertRaises(GBIFError):
            self.gbif.download(DL, self.dir / "too-big.zip", 10)
        self.assertFalse((self.dir / "too-big.zip").exists())

    def test_submit_timeout_not_retried(self):
        count = []
        def timeout(req):
            count.append(1)
            raise httpx.ReadTimeout("simulated upstream timeout")
        up = GBIFClient("fake-user", "fake-password", transport=httpx.MockTransport(timeout))
        with TestClient(create_app(Settings(self.dir / "timeout", True, "test-only-token", "fake-user", "fake-password"), up)) as client:
            one = client.post("/v1/ingestion/gbif/jobs", json=QUERY, headers=HEADER).json()
            two = client.post("/v1/ingestion/gbif/jobs", json=QUERY, headers=HEADER).json()
            self.assertEqual(one["state"], "submit_unknown")
            self.assertEqual(one["id"], two["id"])
            self.assertEqual(len(count), 1)


if __name__ == "__main__":
    unittest.main()
