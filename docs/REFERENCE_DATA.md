# Conservation evidence — development and authorized use

This module builds on the original IUCN, WDPA and BigQuery architecture. It supports
**internal research**, not public redistribution or commercial use. It does not download
real data until an operator deliberately enables live access.

## Source access and permissions

- **GBIF:** register at https://www.gbif.org/ and configure your GBIF username/password for
  asynchronous archive requests. See the GBIF section in the README.
- **IUCN Red List v4:** request API access through your Red List account:
  https://api.iucnredlist.org/. The API is intended for eligible non-commercial research
  and conservation purposes. Review the rules before use; obtain permission before caching
  or persistent storage where required by IUCN.
  [Official API documentation](https://api.iucnredlist.org/api-docs/index.html).
- **Protected Planet v4:** [request access](https://api.protectedplanet.net/request) or obtain
  an authorised file from [Protected Planet](https://www.protectedplanet.net/).
  Review the [data license](https://www.protectedplanet.net/en/legal) and
  [v4 API documentation](https://api.protectedplanet.net/documentation).
  Commercial use and redistribution require appropriate permission. The current source is
  WDPCA, which includes Protected Areas (PA) and Other Effective Area-based Conservation
  Measures (OECM). Its schema uses site and parcel identifiers instead of the legacy WDPA
  identifiers.

Do not commit API tokens, downloaded datasets, raw extracts, or derived restricted records.
Use the ignored `data/` or `reference-inputs/` directories. Source permission is an operator
responsibility; the CLI attestation is not a license or automatic proof of authorization.
No IUCN or Protected Planet data have been requested, persisted, uploaded or included as
fixtures in this repository. Tests use synthetic records.

## Settings

Set environment variables in the same shell that starts the backend; the example
env file does not load automatically. Keep token values local or in a secure secret store.

| Setting | Meaning |
|---|---|
| `GAIANET_OPERATOR_TOKEN` | Strong random bearer token for internal operator endpoints |
| `GAIANET_ENABLE_REFERENCE_ACCESS` | Set true only for an authorised internal environment |
| `GAIANET_ENABLE_REFERENCE_LIVE_LOOKUP` | Set true only after source access is approved |
| `IUCN_API_TOKEN` | IUCN v4 API token |
| `PROTECTED_PLANET_API_TOKEN` | Protected Planet v4 API token |

No reference data are exposed by default. Reference access has its own switch
independent of GBIF ingestion, requires the operator token, and returns no-store
responses. Keep the service on localhost for development and do not expose these
endpoints publicly. Production deployment will require real IAM and restricted storage.

## Live, temporary lookup

When enabled, the following endpoints make narrowly scoped authenticated source calls.
Responses are not stored in the reference warehouse. No automated bulk requests or retry
loops are implemented. The client uses bearer authentication, a delay between calls,
a bounded response size, no redirects and a rate-limit error without retrying.

| Endpoint | Request |
|---|---|
| `POST /v1/reference/iucn/live-lookup` | `{"scientific_name":"Panthera tigris"}` |
| `POST /v1/reference/protected-areas/live-lookup` | `{"site_id": 12345}` (replace with an actual authorised site ID) |

The IUCN lookup obtains the Red List version and current assessment summary, selects
only an exact canonical name, latest global assessment (scope code 1), and refuses
to invent a category for missing, mismatched or ambiguous results. It does not infer
species extinction or population size. Regional categories are not substitutes for a
global assessment. The IUCN response schema was verified by the operator's live tiger and Indian peafowl lookups.

The Protected Planet lookup queries one site without geometry, distinguishes PA/OECM
from IUCN species categories, and returns limited site metadata to the operator.
A live monthly source-release identifier is not verified by this endpoint; a timestamp
is recorded instead. Do not publish or treat these responses as a dated complete
country inventory.

## Local import (only if authorized to store the source)

The CLI imports an authorised CSV or a bounded Protected Planet GeoJSON extract into
`data/references.sqlite3`. It requires explicit storage authorization, source version,
citation, and a local permission-reference label. That label is stored internally but
never returned by the API. The source file SHA-256 and import counts are recorded.
Exact repeated imports are idempotent; malformed rows are rejected; conflicting
duplicate identifiers roll back the entire import.

The current input limit is 64 MiB per extracted file; this is a development importer,
not the entire global dataset or a shapefile/GDB reader. To handle larger releases,
prepare authorised bounded geographic subsets and track their actual scope. GeoJSON
geometry is checked for supported types, WGS84 coordinate ranges and closed polygon
rings, not polygon topology at import time. The v0.6 [conservation screening workflow](CONSERVATION_SCREENING.md)
validates topology at analysis time and excludes unusable polygons. Points are not
converted to boundaries.

### IUCN

Prepare an authorised, normalized UTF-8 CSV with columns:

```text
scientific_name,assessment_id,category_code,scope_code,latest,year_published
```

The name must be a canonical genus/species binomial without author names; the
assessment ID and scope are numeric; `latest` must explicitly be true/false or 1/0;
`year_published` is optional. The category is an official Red List code.
The CSV is a documented intermediate schema, not a claim that an official raw
export uses these exact headings. Do not automate bulk Red List API extraction to
produce this file. Obtain an authorised dataset and storage permission first.

From `backend/` (example PowerShell command; replace version, file, attribution and permission reference):

```powershell
python -m gaianet.reference_import iucn data/reference-inputs/iucn.csv --release 2026-1 --citation "IUCN Red List of Threatened Species, version 2026-1" --permission-reference "local-authorization-record" --authorized-storage
```

### Protected Planet / WDPCA

Current CSV/GeoJSON properties:

```text
SITE_ID,SITE_PID,NAME_ENG,NAME,SITE_TYPE,ISO3,STATUS,IUCN_CAT,REP_AREA
```

Required: site and parcel IDs, name, explicit site type PA or OECM, and country
membership. ISO3 codes may be separated by semicolons or commas. Reported area
is optional, stored as km² metadata and **not summed**; sites and parcels can overlap.
Management category is not a Red List threat category. Legacy WDPA/WD-OECM files
with WDPAID and WDPA_PID require `--legacy-site-type PA` or `OECM` to avoid guessing.

```powershell
python -m gaianet.reference_import protected-planet data/reference-inputs/areas.geojson --release 2026-12 --citation "UNEP-WCMC and IUCN, WDPCA, December 2026" --permission-reference "local-authorization-record" --authorized-storage
```

These release and citation strings are examples; use the actual source release,
attribution and terms. Protected Planet publishes monthly updates, so a current
publication requires appropriate latest-version handling and attribution.

### Query imported batches

Supply the operator Authorization header. Open the interactive API at
http://127.0.0.1:8000/docs. For local requests, use the batch ID returned by the import.

- `GET /v1/reference/batches` — import metadata, release, citation, and row counts.
- `GET /v1/reference/iucn/assessment?batch_id=...&scientific_name=...` — one exact
  latest global assessment, or an explicit not_found/ambiguous result.
- `GET /v1/reference/protected-areas/summary?batch_id=...&country=IND` —
  separate PA and OECM counts, distinct sites, parcel counts and polygon-feature counts.

The summary describes only the chosen imported snapshot, not total national protected
coverage. No raw reference export, restricted geometry endpoint or public sharing route
is provided. Use a single appropriately scoped release at a time; no cross-batch
deduplication or automatic taxonomic reconciliation is asserted.

## Remaining deployment work

- Validate actual licensed source schemas with the account-holder's credentials.
- Agree on cloud storage and usage entitlements. Do not load restricted reference data
  into BigQuery by default; the existing GBIF warehouse schema/export remains separate.
- Use managed persistent storage, IAM and job orchestration for Cloud Run; do not use
  ephemeral container files as a production data store.
- Validate the new local polygon screening against the operator's authorized snapshot.
  Research-grade taxonomic crosswalks and conservation-outcome evidence remain necessary
  before claiming that a species is conserved by a particular area.
