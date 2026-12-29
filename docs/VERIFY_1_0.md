# GaiaNet v1.0: local acceptance checklist (v0.6–1.0)

This release is an internal local research workspace, not a hosted production service.
No migration of the observation/reference database is needed for 0.6–1.0.
Do not delete your data directory or share source credentials.

## Update on Windows

For the original-repository integration branch, first follow [integration setup](INTEGRATION.md).

Stop Uvicorn (Ctrl+C) in the backend PowerShell session. From the existing
`Gaia2.0\backend` directory:

```powershell
git pull --ff-only
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
# Only if you want the optional NASA POWER network lookup:
$env:GAIANET_ENABLE_CLIMATE_LIVE = "true"
.\.venv\Scripts\python.exe -m uvicorn gaianet.api:create_app --factory --reload
```

Retain the environment settings you already use for the operator token, GBIF and
internal reference access. The optional climate flag defaults to false; the
example .env file is documentation, not automatically loaded.
Check http://127.0.0.1:8000/health for version 1.0.0.

## Verify in order

| Version | Action | Expected |
|---|---|---|
| 1.0 | Open /research/atlas, enter existing local operator token, Find imported jobs | Imported jobs only; source configuration indicators do not prove credentials or licensing |
| 0.5 regression | Choose your India job, Load grid; rotate globe and switch 2D grid | 72,273 imported; 209 retained cells; 72,144 retained records for the previously verified whole-job extent, if using the same import |
| 0.6 | Try synthetic demo | Exactly 8 artificial observations, 7 matches (87.5%); clearly labeled synthetic |
| 0.6 real | Load local snapshots, select a permitted Protected Planet polygon snapshot, Run screening | Job-wide matched/not-evaluated partition and geometry quality; **no result expected without permitted snapshot** |
| 0.7 | Select a retained cell, Request weather context (climate flag true) | Daily UTC series and units for the job dates, missing-day count; failures surfaced without invented data |
| 0.8 | Review data quality | Taxonomic reconciliation partition, missing name/key counts, dataset concentration; 1,779 reported names and 1,891 unnamed records for the previously checked import |
| 0.8 real | Load IUCN snapshots, Screen reported names | Category counts, unmatched/ambiguous/ineligible names; **requires permitted local IUCN data** |
| 0.9 | Generate report, download Markdown and JSON | GBIF DOI, archive hash, scope and aggregate methods, no restricted reference results or individual coordinates |
| 1.0 | Navigate between sections, clear session | Job and token cleared from the active page; imported files are not deleted |

For the existing one-species live lookup, `Pavo cristatus` previously matched an
IUCN global LC assessment. This is a historical observation, not an expected
immutable upstream value; confirm the release/assessment returned on your run.

NASA POWER's gridded data may be revised and requires a successful network request.
Do not import synthetic test files into your live database. Protected Planet and IUCN
API access alone does not authorize local storage, bulk processing or redistribution.
Use permitted local snapshots only. No actual threat model, ecological forecast,
public sharing system or production deployment has been validated.

## Developer checks

```
python -m unittest discover -s tests -v
node --check gaianet/static/grid.js
node --check gaianet/static/globe.js
node --test tests/js/globe.test.cjs
```

Optional browser smoke test (install with `python -m pip install playwright` and
`python -m playwright install chromium`, or set GAIANET_CHROMIUM to an existing Chromium
executable; no real source credentials or data): `python tests/browser_smoke.py` from backend. The test uses a temporary
database, artificial boundary and assessment fixtures, and a mocked NASA POWER client.
The browser smoke job is also configured in GitHub Actions.
