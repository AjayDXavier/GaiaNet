# Observation grid — introduced in v0.4.0

This development checkpoint provides coarse **all-taxa** spatial exploration of one
completed local GBIF import. It uses existing occurrence rows (including the
reported-name columns added in v0.3). No schema change, dependency install,
new download, external geospatial service or licensed reference data is needed.

## Open the visual explorer

From the updated repository's `backend/` folder, using the same PowerShell session
that holds your environment configuration:

```powershell
.\.venv\Scripts\python.exe -m uvicorn gaianet.api:create_app --factory --reload
```

Open http://127.0.0.1:8000/research/atlas (the existing /research/grid URL also works), enter an imported job ID and your local
operator token, and select **Load grid**. You can also prefill the job ID using
`/research/grid?job=YOUR_JOB_ID` (never put the operator token in a URL).

The same-origin explorer lets you switch the color metric, inspect a coarse cell
on the grid or in the table, filter by a whole-degree extent and load extra pages.
The 2D map is a plotted latitude/longitude grid, not a country boundary basemap.
Version 0.5 adds a local interactive WebGL globe and single-species IUCN evidence panel;
see [atlas controls and provenance](RESEARCH_ATLAS.md).
The token is held in browser memory only; no local storage, external map service,
telemetry or cache is used. Reload/close the page when finished. Keep FastAPI bound
to localhost; the data API is an internal development interface, not a public
map or a replacement for production identity and access controls.

## API

`GET /v1/research/jobs/{job_id}/grid`

This uses the same reference-access switch and operator bearer authorization as the
species evidence endpoints, but does **not** need live GBIF/IUCN/Protected Planet
credentials and makes no external requests. Existing research jobs are read-only.

Optional query parameters:

- `west=-180&south=-90&east=180&north=90`: integer **cell edges**, not an arbitrary
  point-filtering rectangle. West/east differ; south is strictly below north.
  West greater than east selects an extent crossing the antimeridian.
- `limit=500`: up to 1,000 cells per page.
- `offset=0`: zero-based offset; follow `analysis.next_offset` for the next page.

Unrecognized parameters (including species filters or alternative resolution)
are rejected. Results are ordered by descending occurrence count, then southern
latitude and western longitude.

Example:

```powershell
$jobId = "YOUR_IMPORTED_JOB_ID"
$headers = @{Authorization="Bearer YOUR_OPERATOR_TOKEN"}
$grid = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/research/jobs/$jobId/grid" -Headers $headers
$grid.analysis
$grid.features | Select-Object -First 5 -ExpandProperty properties | Format-Table
```

The response is a GeoJSON FeatureCollection with integer degree cell polygons,
GBIF provenance (download DOI, SHA-256, query) and analysis metadata. Each retained
cell has:

| Property | Meaning |
|---|---|
| `records` | Accepted occurrence record count within this cell, one import |
| `named_records` | Records with a supported reported species binomial |
| `observed_species_names` | Distinct reported binomials; not verified taxonomic richness |
| `source_datasets` | Number of contributing GBIF dataset identifiers |
| `dominant_dataset_share` | Fraction of cell records from its most represented dataset |
| `cell_area_km2` | Full spherical cell area, using radius 6371.0088 km |
| `records_per_1000_km2` | Record count divided by full cell area and multiplied by 1,000 |

Cell edges are 1 degree apart in WGS84 longitude and latitude. Internal binning
uses mathematical floor even for negative coordinates, places longitude +180 at
-180, and places latitude +90 in the final northern cell. The area calculation
accounts for latitude, but it does **not** measure terrestrial, marine, habitat or
national area. The grid is not equal-area.

The analysis field reports the full job's imported record count and the total
**retained** cells/records in the selected extent, independently of pagination.
It deliberately does not return the count or location of suppressed cells or
their records inside an arbitrary extent. Don't sum cell-level species richness:
the same reported name can occur in more than one cell.

## Interpretation and safety

Only cells containing at least 10 records **and** 3 distinct valid reported species
names are retained. Bounds select whole cells only; alternate resolutions and
species-specific maps are not implemented. No individual observations, species
names per cell, precise location, source dataset IDs or restricted reference
geometry are included. Existing imports with no stored reported names cannot meet
the richness threshold; no names are guessed from raw labels.

The fixed grid and thresholds reduce spatial detail but do not guarantee anonymity
or establish a formal privacy mechanism. Do not publish these outputs without
reviewing sensitive-species disclosure and source licence requirements. Retained
cells indicate records, not occupancy, absence, species distribution/ranges,
population, unbiased richness or ecosystem health. Large record counts can reflect
reporting effort, and dataset concentration is only one sampling-bias indicator.
Coordinate uncertainty and uneven survey effort have not been corrected. No
protected-area intersections, overlap or area-coverage calculations are included.

A future protected-area analysis needs authorized storage and usable polygon data,
validated coordinate systems and geospatial intersections, along with a defined
research sampling design. Never infer polygons from protected-area point records.

## Verification

Run `python -m unittest discover -s tests -v` from backend. Grid tests cover
integer boundary and antimeridian behavior, spherical area, privacy suppression,
scope and pagination, authentication, invalid parameters, empty imports and the
local HTML shell. Synthetic fixture tests do not replace validation on your
actual archive.
