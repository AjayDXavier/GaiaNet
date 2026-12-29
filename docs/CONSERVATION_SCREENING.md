# Conservation boundary screening — v0.6.0

This checkpoint screens occurrence coordinates from a **single** imported GBIF job
against usable protected-area (PA) and Other Effective Area-based Conservation
Measure (OECM) polygons from **one** authorized local Protected Planet snapshot.
It returns whole-job aggregate counts, not a raw occurrence or protected-area map.
No upstream API call, export, cloud storage or derived result persistence is made
by this workflow.

## Install and open

Stop the backend, pull the changes and install the updated requirements from
`backend/`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn gaianet.api:create_app --factory --reload
```

The new dependencies are Shapely 2.x (GEOS), NumPy, and pycountry (ISO country
codes). Keep the existing SQLite data directory. There is no database migration
or additional GBIF download.

Open http://127.0.0.1:8000/research/atlas and load your existing GBIF job as usual.
The **Conservation boundary screening** panel is below the conservation evidence
panel. Select **Try synthetic demo** to exercise the algorithm: eight artificial
records are compared to three artificial polygons. Seven match at least one
polygon (3 PA only, 2 OECM only, 2 both), and one does not. The demo is explicitly
labelled synthetic, uses no real job/batch records and stores nothing.

## Real analysis prerequisites

1. Obtain a Protected Planet data extract and verify you have permission for
   local storage **and the proposed internal spatial analysis**. An API token
   alone is not proof of storage, analysis or redistribution rights. Do not
   automate bulk extraction or bypass data access restrictions.
2. Prepare an authorized, appropriately scoped WGS84 GeoJSON polygon extract
   using the normalized [reference-data schema](REFERENCE_DATA.md). Its
   attribution, release and authorization must be accurate. A CSV or point-only
   snapshot is not adequate. Keep source files in the ignored local data folder.
3. Use the existing reference import CLI, replacing the file, release, citation
   and permission record with your actual values. This command is an example, not
   a claim that the supplied release or file exists:

```powershell
.\.venv\Scripts\python.exe -m gaianet.reference_import protected-planet data/reference-inputs/areas.geojson --release YOUR_RELEASE --citation "YOUR_ACTUAL_CITATION" --permission-reference "YOUR_LOCAL_PERMISSION_RECORD" --authorized-storage
```

Only use the explicit storage attestation when it is true. In the atlas, select
**Load local snapshots**, select the authorized imported release and **Run
screening**. The engine compares the entire loaded job, **not** the visible map
extent. It derives the alpha-3 country from the GBIF job's alpha-2 country code.

The protected API route is:

`POST /v1/research/jobs/{job_id}/conservation-coverage`

Body: `{"batch_id":"YOUR_LOCAL_REFERENCE_BATCH_ID"}`

The isolated demo uses `GET /v1/research/conservation/demo`. Both require the
same reference-access switch and operator bearer token as the other research APIs.
Neither requires live reference lookup enabled.

## Method and quality controls

Records within the job are compared to source polygons associated with the job
country. Adopted, designated, established and inscribed statuses are included by
this conservative screening convention; proposed, missing and other statuses
are excluded, not inferred to represent conservation absence.

- Shapely validates each polygon's topology, rejects empty, invalid, unsupported
  wide/unsplit-antimeridian or polar geometries, and accepts valid Polygon or
  MultiPolygon components, including polygons with holes. It does not silently
  repair malformed topology or turn points into artificial buffers.
- An STRtree spatial index and the exact planar `covered_by` predicate find
  records on or inside boundaries. PA and OECM matches are tracked separately.
  Repeated/overlapping parcel hits do not duplicate occurrence records.
- Coordinates are interpreted in WGS84 longitude/latitude using planar geometry,
  not geodesic edges; no areas are calculated. Points exactly at ±180 degrees or
  the poles, and invalid coordinates, are not evaluated. No uncertainty buffers
  are applied, and the original import does not retain coordinate uncertainty.
- Reported quality counts by type show usable polygons, excluded status,
  point-only, missing geometry, invalid topology and unsupported extent.
  Exclusions follow that order: a parcel with an excluded status is not also
  counted as a geometry exclusion. Source-level rejected records remain in the
  import metadata. An absent type is explicitly not evaluated.
- Missing country polygons or a snapshot with no usable polygons produces an
  explicit conflict error instead of fabricated zero coverage. Limits: 10,000
  country parcels, 2 million usable polygon vertices, one million imported
  records, with bounded record chunks. Source import limits are unchanged.

## Interpreting results

The four mutually exclusive bins are PA match only, OECM match only, both,
and no match in the usable snapshot. Their sum equals evaluated records.
'Not evaluated' records are separate. Matched share is the fraction of
evaluated occurrence records matching at least one usable polygon (or null
if no records were evaluated). The response includes both GBIF and snapshot
provenance and evaluated site types. No-match in the usable snapshot **does not**
mean outside protected/conserved areas nationally, or an identified conservation
gap. A later snapshot does not establish the designation at the event date.
This is not a national area coverage percentage, species richness estimate,
population measurement or proof of management effectiveness.

The analysis is operator-only. No site IDs, spatial subdivisions, individual
coordinates, species-specific spatial matches or raw boundaries are returned.
Restricted-source permission and sensitivity still need review; aggregate
screening is not a formal anonymization guarantee. Do not publicly share
derived results unless the relevant terms and disclosure controls allow it.
The user must independently validate snapshot completeness and schema.

## Verification and next work

The backend tests use entirely artificial reference features and records, including
holes, overlapping polygons, exact boundaries, invalid topology, missing geometry,
antimeridian behavior, country scope, authorization and record-count invariants.
No real Protected Planet dataset has been used to validate this workflow yet.

Climate/environmental data, verified ecological gap metrics, licensed boundary
overlays and reviewed scientific report export remain future increments.

References:
- [Protected Planet data terms](https://www.protectedplanet.net/en/legal)
- [Shapely STRtree predicates](https://shapely.readthedocs.io/en/stable/strtree.html)
