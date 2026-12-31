# GaiaNet 2.0 · release candidate

GaiaNet is a private single-operator research system, not an automated ecological decision maker or a public multi-user service. This release retains the original SEED project history, credited original work, and compatible Streamlit and classic atlas entrypoints. The release candidate implements the planned v1.3–2.0 milestones together.

## What's new

- **Environmental context:** for a cell independently retained in two compatible imported windows, explicitly request NASA POWER daily weather twice at the coarse cell center. The server validates both jobs and cells before any external call. It returns two provider summaries and differences in temperature mean, humidity mean (percentage points), and precipitation total only when each parameter has complete data in both periods. No climate trend, habitat suitability or cause of observation change is inferred.
- **Research Studio:** a React single-page interface served by the existing FastAPI process at `/research/studio`. It includes authenticated workspace/job discovery; GBIF preview, submission, explicit refresh and import; coarse interactive WebGL atlas and weather; photo candidates; exact-name GBIF and global IUCN evidence; signed temporal comparisons and paired weather; permitted local boundary/Red List screening; GBIF-only report downloads. The classic atlas and legacy Streamlit remain available.
- **Optional Gemini photo analysis:** a server key and explicitly selected supported model, up to 8 MiB JPEG/PNG uploads, single frame up to 20 megapixels. Photos are re-encoded without metadata at up to 1600 px, sent only on explicit action, and not stored locally. No raw provider exception or key is returned. Results remain unverified candidate suggestions. Provider processing/retention is subject to the user's Gemini account terms; removing metadata is not anonymization.
- **Private container profile:** local-only port binding, persistent named volume, non-root backend, read-only container root, reduced capabilities, healthcheck, separate opt-in provider settings. No cloud account, public service, or paid resource is created.
- **Security:** all research data routes, including the previously public occurrence summary, require operator authorization. `/health`, documentation, static UI shells and the ingestion preview remain public, with no private dataset response. API responses use no-store; credentials stay in browser memory and are not passed in URLs. Provider keys are server-side only for Studio.

## Existing Windows installation

Stop the FastAPI process using Ctrl+C; do not close its terminal or lose existing local env variables. Back up the stopped database. Run these commands from the root of the existing `GaiaNet-integrated` checkout on `gaia-v2-integration`:

```powershell
git pull --ff-only
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn gaianet.api:create_app --factory --reload --host 127.0.0.1 --port 8000
```

Keep the current `GAIANET_DATA_DIR` pointing to the existing database. Do not submit another download merely to upgrade. Open:

- http://127.0.0.1:8000/health — expected version 2.0.0.
- http://127.0.0.1:8000/research/studio — React Studio (enter existing operator token).
- http://127.0.0.1:8000/research/atlas — classic atlas.
- Original `app.py` Streamlit process is optional and remains independent.

The checked-in minified React bundle runs without installing Node on the user's machine. To rebuild from source, use Node 22+ and `cd frontend; npm ci; npm run build`. The lockfile pins the package versions; third-party notices are included beside the bundle.

### Enable Studio photo analysis (optional)

Use the same backend PowerShell terminal, after stopping Uvicorn. Enter your own Gemini API key locally without showing it in chat or source control. Use the exact Gemini model you verified in the legacy Streamlit model picker:

```powershell
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "Gemini API key" -AsSecureString)).Password
$env:GAIANET_GEMINI_MODEL = "<your verified Gemini model ID>"
$env:GAIANET_ENABLE_GEMINI_LIVE = "true"
```

Replace the placeholder before running and restart FastAPI. No default paid model or automatic inference is configured. If disabled, manually enter a scientific binomial or use the original Streamlit app. Do not use a photo without permission; Gemini may process or retain submitted pixels under your account's terms.

## Local container deployment (optional)

Prerequisites: Docker with Compose plugin, authorized data access and any required provider credentials. Run `docker compose config --quiet` to validate. Use a local ignored `.env` or process environment; never commit it. Set a strong operator token and enable internal reference access explicitly; all live providers are disabled by default.

```powershell
docker compose up --build -d
docker compose ps
```

Visit the same local Studio address. The named volume starts empty; it does **not** magically contain the Windows installation's database. If you need to migrate existing data, stop both services, back up all SQLite files, and copy the database files into the volume using a controlled migration. Never run two independent writers or share private data with a public host. `docker compose down` stops containers; do not use `down -v` unless intentionally deleting the data volume.

This is a local deployment profile, not production cloud infrastructure. Before any cloud deployment, choose a provider and persistent backing store, add TLS, user identity/access controls, external secret management, request limits and monitoring, a backup/restore plan, license compliance review, data residency review and security testing. Cloud Run cannot be treated as persistent SQLite storage without a suitable durable architecture. No cloud deployment, billing, or license authorization has been completed.

## Acceptance checklist

- Connect with operator token; invalid token is rejected. Confirm existing imported job count and DOI.
- Select **Observation atlas** → **Load observation grid**. Inspect a cell. If enabled, request weather.
- **Species identification** → optionally upload a permitted image and explicitly identify; check candidate with local imports and separately request IUCN. A missing match is not absence.
- **Temporal & weather** → **Try synthetic demo**. It is fictional and never enters a real report. For actual comparisons import a second same-country, equal-duration, nonoverlapping window; then select a shared cell and opt in to paired weather.
- **Conservation** → use authorized snapshots only; try the distinctly labeled synthetic boundary demo if none are present.
- **Research reports** → generate, download JSON and Markdown. Reports omit external restricted evidence, AI outputs and weather data.
- Clear the operator session; browser memory is cleared. The classic dashboard and atlas remain available.

Automated verification uses synthetic test fixtures and mocked provider responses. A full live comparison requires two compatible real imports; real Gemini, NASA POWER, IUCN and Protected Planet use depends on local settings/access. The browser tests exercise both interfaces in Chromium, including mobile overflow and report downloads. The container configuration is provided but must be built and tested where Docker is installed.
