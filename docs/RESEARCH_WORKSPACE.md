# GaiaNet 2.0 — Biodiversity Intelligence

GaiaNet 2.0 continues [the original SEED 2025 GaiaNet project](https://github.com/AjayDXavier/GaiaNet),
with a particular focus on finishing the original GBIF, Cloud Run, IUCN and BigQuery architecture.

This **v1.0.0 local research workspace** integrates GBIF ingestion, an internal conservation
reference layer, a 3D atlas, optional NASA POWER weather context, authorized reference screening,
and GBIF aggregate reports. It is not a public hosted or validated ecological prediction system.
Live ingestion, reference access and climate queries are deliberately disabled by default.

## Implemented

- Integrated local workspace: discover imported jobs, review source configuration, navigate research panels, clear the browser session. See the [v0.6–1.0 verification checklist](VERIFY_1_0.md).

- FastAPI health, query preview, operator-protected submission, refresh and import endpoints.
- GBIF Darwin Core Archive request using bounded country/date filters, coordinate validation,
  geospatial quality checks and selected bases of record.
- Durable local SQLite job state, idempotent submission, and explicit job transitions.
- Download metadata including DOI; bounded HTTPS archive downloads and SHA-256 provenance.
- Streaming validation of the interpreted occurrence table, duplicate handling and rejection counts.
- Aggregate observation summaries that deliberately do not claim to estimate population.
- NDJSON export to prepare records for BigQuery and SQL table/geospatial view definitions.
- Container definition, secret-safe ignore rules and CI configuration.
- Optional, operator-only IUCN Red List v4 and Protected Planet v4 single-record lookups.
- Permission-gated local CSV/GeoJSON reference import with source version, attribution,
  SHA-256, deduplication, rollback on conflicting IDs and schema validation.
- Latest-global Red List evidence queries and distinct PA/OECM site/parcel summaries
  without publishing restricted coordinates or raw reference datasets.
- Species inventories using GBIF's reported species names and identifiers, with
  explicit missing-key and name/key conflict flags; bounded, operator-initiated
  matching of an individual species to IUCN's global assessment without persistence.
- Operator-only, all-taxa one-degree observation grids, coarse GeoJSON cell polygons,
  record density, observed-name richness, dataset concentration, and full-cell extent filtering.
- Local research atlas: interactively rotate, zoom and inspect a WebGL globe with
  Natural Earth coastlines, 3D metric relief, switchable four-metric layers, and the
  existing 2D grid. Optional single-species IUCN evidence lookup in the atlas.
  No external map services, browser-stored tokens or raw point responses.
- Operator-only occurrence-to-polygon screening against one authorized local Protected
  Planet snapshot: validated geometry, ISO country matching, PA/OECM overlap
  deduplication, explicit exclusions and whole-job aggregate results. Clearly labelled
  synthetic demonstration is available without any real boundary data.

## Run locally (Windows PowerShell)

From the extracted repository:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn gaianet.api:create_app --factory --reload
```

Open http://127.0.0.1:8000/docs for the interactive API and
http://127.0.0.1:8000/health to check it.

Try a safe preview without credentials. For example, in the API docs enter:

```json
{
  "country": "IN",
  "start_date": "2025-11-01",
  "end_date": "2025-11-07"
}
```

The preview will display the intended GBIF request but will not send a request or email.

### Live ingestion (optional)

Only enable live ingestion deliberately. Set the variables from `.env.example` in your local
shell or managed secret store. For example, PowerShell accepts
`$env:GAIANET_ENABLE_LIVE_INGEST = "true"`. Set a strong, random
`GAIANET_OPERATOR_TOKEN` and your own `GBIF_USERNAME` and `GBIF_PASSWORD` through a secure local
method. Do not put them in source, chat, or commits. Restart the service after configuration.
The service does not load the example env file automatically.

Supply `Authorization: Bearer <operator-token>` on ingestion endpoints.

| Route | Purpose |
|---|---|
| `GET /health` | Service health |
| `POST /v1/ingestion/gbif/preview` | Build a request locally |
| `POST /v1/ingestion/gbif/jobs` | Submit one live GBIF job |
| `GET /v1/ingestion/jobs` | List ingestion jobs (operator only) |
| `GET /v1/ingestion/jobs/{job_id}` | Poll local job state |
| `POST /v1/ingestion/jobs/{job_id}/refresh` | Check GBIF status and DOI |
| `POST /v1/ingestion/jobs/{job_id}/import` | Download and normalize the completed archive |
| `GET /v1/observations/summary` | Operator-authorized country/taxon record totals; no specific coordinates |

Wait until GBIF reports a successful download and the job becomes `ready` before importing.
Version 0.3.1 accepts the observed GBIF HTTPS redirect to `occurrence-download.gbif.org`.
Other unapproved hosts, non-HTTPS links, URL credentials and nonstandard ports remain
blocked. An archive download failure leaves the existing job ready for an import retry;
do not resubmit the upstream request.
Identical requests reuse the local job ID. A `submit_unknown` job may have been accepted by GBIF;
check your GBIF account before any retry. No automatic request retries are performed.
If the process stops while `submitting` or `importing`, reconcile the job manually before
restarting that operation. The first version intentionally does not include automatic
crash recovery or a background task worker.

### Export to BigQuery

After an import finishes, run this from `backend/`:

```powershell
python -m gaianet.export YOUR_JOB_ID export.ndjson
```

The command creates a new newline-delimited JSON export, preserving record IDs, datasets,
licenses, download DOI and archive checksum. It will not overwrite an existing file.
Create the destination schema from `sql/bigquery.sql` after replacing its project and dataset
placeholders, then load the export as newline-delimited JSON. It has not been deployed or
tested against a live BigQuery project yet.

Never expose precise positions of sensitive species without appropriate safeguards.

## Conservation reference layer

See [reference-data setup and authorized import guide](REFERENCE_DATA.md) for
IUCN / Protected Planet account setup, accepted file schemas, internal lookup routes,
source permissions, and limitations. Live reference calls do not persist responses;
local import requires documented storage authorization. No source records are included
in the repository.

## Research: connect GBIF occurrences to IUCN evidence

See [species evidence workflow](SPECIES_EVIDENCE.md) for the new job-scoped
inventory and evidence endpoints, migration limitations, and local test commands.

## Geospatial intelligence

Open [the local research atlas](http://127.0.0.1:8000/research/atlas) after an import
and sign requests with your operator token. Install the updated backend requirements (v0.6 adds Shapely, NumPy and pycountry);
no re-download or database migration is required. The globe uses browser WebGL.
See [atlas controls, basemap provenance, and limitations](RESEARCH_ATLAS.md)
and [grid semantics](SPATIAL_GRID.md).

## Conservation boundary screening

The atlas offers a separate synthetic demo and a guarded workflow for real GBIF
occurrences against an authorized local Protected Planet polygon snapshot. See
[screening methodology and setup](CONSERVATION_SCREENING.md). Neither the
endpoint nor the atlas exposes protected-area geometries or individual occurrence
positions. Results are not measures of land/sea coverage or conservation outcomes.

## Tests

```powershell
cd backend
python -m unittest discover -s tests -v
# Optional frontend tests, with Node.js 22 or later installed:
node --test tests/js/globe.test.cjs
```

The tests use synthetic archive and reference records with mocked GBIF, IUCN and Protected Planet HTTP responses; no live credentials,
emails, or API requests are involved. Tested locally with Python 3.12, FastAPI, Pydantic 2,
and HTTPX. These are development fixtures, **not** real biodiversity observations.

## Architecture and next increments

```text
GBIF API -> asynchronous ingestion jobs -> raw DWCA -> validated occurrence records
                                                 -> NDJSON -> BigQuery geographic view
                                                 -> aggregate FastAPI queries
Reference data -> authorised snapshots / bounded live lookups -> conservation evidence
Imported job -> species inventory -> exact-name IUCN evidence candidate
Imported job -> coarse observation grid -> local 3D research atlas / 2D explorer
Imported job + authorized polygon snapshot -> occurrence boundary screening
Next: verified taxonomic concept crosswalks, environmental context and reviewed report generation
Next: Next.js research workspace, cloud deployment and reporting tools
```

SQLite and local archives are suitable for development only. Before deploying to Cloud Run,
migrate job persistence and raw archive storage to managed durable services; introduce a
scheduled worker, automatic recovery and retry policies, rate limits and cloud identity. Do
not rely on Cloud Run's container filesystem for persistent records.

See [provenance and migration notes](PROVENANCE.md) for links to the original contributors'
commits, the inherited design, and the source-history limitation of this checkpoint.

GBIF documentation:
- [API Downloads](https://techdocs.gbif.org/en/data-use/api-downloads)
- [Occurrence Download Formats](https://techdocs.gbif.org/en/data-use/download-formats)

## Weather context

Optional NASA POWER daily cell-center lookup: see [Climate context](CLIMATE_CONTEXT.md).

## Evidence screening

Job-wide taxonomic quality and optional authorized IUCN snapshot screening: [methods and limits](BIODIVERSITY_SCREENING.md).

## Research reports

Job-scoped GBIF aggregate reports (Markdown and JSON), [provenance and limits](RESEARCH_REPORT.md).
