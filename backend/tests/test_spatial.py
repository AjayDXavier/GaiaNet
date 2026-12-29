import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from gaianet.api import create_app
from gaianet.dwca import normalize
from gaianet.settings import Settings
from gaianet.spatial import cell_area_km2, observation_grid
from gaianet.store import Store
from test_evidence import BASE, HEADER, QUERY, create_job

NAMES = ("Example alpha", "Example beta", "Example gamma")


def records(start, count, lon, lat, names=NAMES, add_missing=False):
    """Synthetic grid fixtures; each cell contains predictable source counts."""
    return [normalize({**BASE, "gbifID": str(start + i), "decimalLongitude": str(lon),
        "decimalLatitude": str(lat), "datasetKey": "fixture-source-a" if i < count - 3 else
        "fixture-source-b", "species": None if add_missing and i == count - 1 else names[i % len(names)],
        "speciesKey": str(101 + i % len(names))}) for i in range(count)]


class SpatialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.store = Store(self.path / "gaianet.sqlite3")
        self.settings = Settings(self.path, operator_token="fixture-token", reference_access_enabled=True)
        self.iucn, self.gbif, self.protected = Mock(), Mock(), Mock()
        self.client = self.enterContext(TestClient(create_app(self.settings, client=self.gbif,
            iucn_client=self.iucn, protected_client=self.protected)))
        self.job = create_job(self.store, [
            *records(1, 12, 78.4321, 17.6543, add_missing=True),
            *records(20, 10, -0.25, -0.25),
            *records(40, 10, 79, 18),  # exact positive cell boundary
            *records(60, 9, 80.5, 18.5),  # fewer than 10 records
            *records(80, 12, 81.5, 19.5, names=("Example alpha", "Example beta")),
            *records(100, 10, 180, 90),  # canonical antimeridian and pole
            *records(120, 10, 179.7, 89.7),
            *records(140, 10, -180, -90),
        ])
        self.url = f"/v1/research/jobs/{self.job}/grid"

    def grid(self, **params):
        response = self.client.get(self.url, params=params, headers=HEADER)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.json()

    def test_grid_counts_provenance_and_no_precise_locations(self):
        result = self.grid()
        self.assertEqual(result["type"], "FeatureCollection")
        self.assertEqual(result["analysis"]["job_imported_records"], 83)
        self.assertEqual(result["analysis"]["retained_records"], 62)
        self.assertEqual(result["analysis"]["retained_cells"], 6)
        self.assertEqual(result["gbif"]["doi"], "10.test/fixture")
        cell = result["features"][0]
        self.assertEqual(cell["id"], "78:17")
        self.assertEqual(cell["geometry"], {"type":"Polygon","coordinates":[[[78,17],[79,17],[79,18],[78,18],[78,17]]]})
        p = cell["properties"]
        self.assertEqual((p["records"],p["named_records"],p["observed_species_names"],p["source_datasets"]),(12,11,3,2))
        self.assertEqual(p["dominant_dataset_share"], .75)
        self.assertAlmostEqual(p["records_per_1000_km2"],12*1000/cell_area_km2(17),places=3)
        text=json.dumps(result)
        for forbidden in ("78.4321", "17.6543", "Example alpha", "fixture-source-a", "gbif_id", "suppressed_records"):
            self.assertNotIn(forbidden,text)
        self.gbif.status.assert_not_called()
        self.iucn.lookup.assert_not_called()
        self.protected.lookup.assert_not_called()

    def test_cell_edges_and_polygon_geometry(self):
        cells={f["id"]:f for f in self.grid()["features"]}
        self.assertEqual(set(cells), {"78:17","-1:-1","79:18","-180:89","179:89","-180:-90"})
        for f in cells.values():
            ring=f["geometry"]["coordinates"][0]
            self.assertEqual(ring[0],ring[-1])
            self.assertTrue(all(isinstance(x,int) and isinstance(y,int) and -180<=x<=180 and -90<=y<=90 for x,y in ring))
            self.assertGreater(f["properties"]["cell_area_km2"],0)
        self.assertAlmostEqual(cell_area_km2(-90),cell_area_km2(89))
        self.assertAlmostEqual(sum(cell_area_km2(s) for s in range(-90,90))*360,
                               4*math.pi*6371.0088**2, places=5)

    def test_extent_read_only_does_not_disclose_suppressed_cell(self):
        self.assertEqual([c["id"] for c in self.grid(west=78,east=79,south=17,north=18)["features"]],["78:17"])
        hidden=self.grid(west=80,east=81,south=18,north=19)
        self.assertEqual((hidden["analysis"]["retained_cells"],hidden["analysis"]["retained_records"]),(0,0))
        self.assertEqual(hidden["features"],[])
        self.assertNotIn("suppressed_records", hidden["analysis"])
        self.assertNotIn("suppressed_cells", hidden["analysis"])
        self.assertEqual(hidden["analysis"]["job_imported_records"],83)
        self.assertEqual(hidden["features"],self.grid(west=82,east=83,south=18,north=19)["features"])

    def test_antimeridian(self):
        result=self.grid(west=179,east=-179,south=89,north=90)
        self.assertEqual({f["id"] for f in result["features"]},{"179:89","-180:89"})
        self.assertEqual(result["analysis"]["retained_records"],20)

    def test_page_order_stable_and_pagination(self):
        all_cells=self.grid()["features"]
        one=self.grid(limit=2)
        second=self.grid(limit=2,offset=one["analysis"]["next_offset"])
        last=self.grid(limit=2,offset=second["analysis"]["next_offset"])
        self.assertEqual(one["features"]+second["features"]+last["features"],all_cells)
        self.assertIsNone(last["analysis"]["next_offset"])
        self.assertEqual(last["analysis"]["retained_records"],62)
        past=self.grid(offset=100)
        self.assertEqual(past["features"],[])
        self.assertIsNone(past["analysis"]["next_offset"])

    def test_query_rejects_partial_or_unsupported_filters(self):
        for params in ({"west":78.4},{"west":30,"east":30},{"south":18,"north":17},
                       {"limit":1001},{"offset":-1},{"scientific_name":"Example alpha"},
                       {"grid_degrees":0.1},{"min_records_per_cell":1}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.url,params=params,headers=HEADER).status_code,422)

    def test_job_scoping_and_gate(self):
        other=create_job(self.store,records(1,20,0.1,0.1),key="other",query={**QUERY,"start_date":"2025-10-01"})
        self.assertEqual(self.grid()["analysis"]["retained_records"],62)
        body=self.client.get(f"/v1/research/jobs/{other}/grid",headers=HEADER).json()
        self.assertEqual(body["analysis"]["retained_records"],20)
        self.assertEqual(self.client.get(self.url).status_code,401)
        self.assertEqual(self.client.get("/v1/research/jobs/nonexistent/grid",headers=HEADER).status_code,404)
        pending=create_job(self.store,[],key="pending",query={**QUERY,"start_date":"2025-09-01"},complete=False)
        self.assertEqual(self.client.get(f"/v1/research/jobs/{pending}/grid",headers=HEADER).status_code,409)
        with TestClient(create_app(Settings(self.path))) as disabled:
            self.assertEqual(disabled.get(self.url,headers=HEADER).status_code,503)

    def test_empty_import_and_viewer_shell(self):
        other=create_job(self.store,[],key="empty",query={**QUERY,"start_date":"2025-08-01"})
        response=self.client.get(f"/v1/research/jobs/{other}/grid",headers=HEADER)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["features"],[])
        viewer=self.client.get("/research/grid")
        self.assertEqual(viewer.status_code,200)
        self.assertEqual(viewer.headers["Cache-Control"],"no-store")
        self.assertIn("connect-src 'self'",viewer.headers["Content-Security-Policy"])
        self.assertIn("/research/assets/grid.js",viewer.text)
        self.assertIn("/research/assets/globe.js",viewer.text)
        self.assertIn('id="view-globe"',viewer.text)
        self.assertIn('id="view-grid"',viewer.text)
        self.assertIn('id="evidence-form"',viewer.text)
        self.assertEqual(self.client.get("/research/atlas").text,viewer.text)
        self.assertEqual(self.client.get("/research/assets/globe.js").status_code,200)
        land=self.client.get("/research/assets/land110.json")
        self.assertEqual(land.status_code,200)
        self.assertEqual(len(land.json()["polygons"]),127)
        self.assertNotIn("fixture-token",land.text)
        self.assertNotIn("fixture-token",viewer.text)
        self.assertEqual(self.client.get("/research/assets/grid.js").status_code,200)
        self.assertEqual(self.client.get("/research/assets/grid.css").status_code,200)


if __name__ == "__main__":
    unittest.main()
