# Job-scoped species evidence (0.3)

This checkpoint connects an imported GBIF Darwin Core Archive with a single on-demand IUCN
global assessment. It does not establish a verified taxonomic concept crosswalk or analyse
protected-area overlap. Access is internal, operator-only and switched off by default.

## Start or update locally

Stop the backend, pull the updated repository, and restart from `backend/`. The SQLite
migration is additive; retain the existing local data directory. Do not delete or resubmit
an existing job to upgrade.

Use the same shell that already contains the operator and source environment variables:

```powershell
.\.venv\Scripts\python.exe -m uvicorn gaianet.api:create_app --factory --reload
```

Set `GAIANET_ENABLE_REFERENCE_ACCESS=true` and the operator token in that shell.
For the on-demand IUCN assessment also enable `GAIANET_ENABLE_REFERENCE_LIVE_LOOKUP=true`
and provide the approved IUCN token. The inventory itself makes no live calls and does
not require GBIF credentials. Existing GBIF submission/refresh/import guards are unchanged.

## 1. Complete a GBIF import

Refresh a previously submitted job until its state is `ready`, then import it once.
If it is already imported, the import endpoint is idempotent. See the [README](../README.md).
Do not run overlapping refresh/import loops.

## 2. Inspect the species inventory

`GET /v1/research/jobs/{job_id}/species?limit=25&offset=0`

Send the operator bearer header. The response contains the selected job ID, query,
download key, DOI, archive checksum, observation counts, number of rows lacking
a usable reported species name, total distinct reported names and a paginated list.

The inventory uses the archive's interpreted `species` and `speciesKey` columns
([GBIF term definitions](https://techdocs.gbif.org/en/data-use/download-formats)).
Names use the existing conservative canonical binomial validator; names that do not
fit it are left unresolved. GaiaNet never derives a species from arbitrary
`scientificName` text or removes subspecies epithets/authorship heuristically.

Each row is labelled:

- `candidate`: one reported key for every record with that name, and no conflicting
  reported name for that key in this import.
- `conflicting_keys`: the same name has more than one reported species key.
- `conflicting_names`: the same species key has different reported species names.
- `missing_keys`: one or more records with this name lack a usable reported key.

A candidate is a locally consistent name/key pair, not a confirmed biological species
concept across taxonomies. Keys are scoped to the selected download; comparisons
across taxonomy versions and downloads are intentionally not implemented. Counts are
distinct accepted occurrence records within one import, not individuals, occupancy,
abundance, national biodiversity totals or population estimates. No coordinates,
restricted source geometry or raw IUCN records are exposed by these routes.

Example PowerShell (use the actual job ID and your local operator token):

```powershell
$jobId = "YOUR_IMPORTED_JOB_ID"
$headers = @{Authorization="Bearer YOUR_OPERATOR_TOKEN"}
$base = "http://127.0.0.1:8000/v1/research/jobs/$jobId"
$inventory = Invoke-RestMethod -Uri "$base/species?limit=25" -Headers $headers
$inventory.species | Format-Table
```

## 3. Request one assessment for a candidate

`POST /v1/research/jobs/{job_id}/iucn-evidence`

Select **one actual candidate name** from the inventory. The endpoint refuses absent
names or conflicting/missing keys before contacting IUCN. It returns the selected
GBIF job provenance, candidate record count, Red List release/assessment and an
explicit `crosswalk_status` (e.g. `exact_name_candidate`, `not_found`, `ambiguous`).

```powershell
$species = "EXACT_CANDIDATE_NAME_FROM_INVENTORY"
Invoke-RestMethod -Uri "$base/iucn-evidence" -Method Post -Headers $headers `
  -ContentType "application/json" -Body (@{scientific_name=$species} | ConvertTo-Json)
```

No bulk lookup, automatic polling, cache, data persistence or redistribution is
implemented. Apply the approved source terms. The returned global assessment is
not a regional assessment or a historical assessment at the observation dates.
Protect the operator token and do not publish derived sensitive location evidence.

## Existing imports and limitations

The additive SQLite migration preserves rows and jobs but leaves the new taxonomy
columns null for old imports, since the old schema never stored these fields.
They appear as unresolved in the inventory. If you have an already-imported archive,
do not delete the database; a verified archive backfill is a separate future migration.
New imports populate the columns when provided by GBIF. The existing BigQuery NDJSON
export contract is unchanged; taxonomic columns are currently local-only.

The evidence endpoints have synthetic fixture coverage. Live GBIF archive import and
job-scoped IUCN evidence have not yet been tested on the user's actual download.
