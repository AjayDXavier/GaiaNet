# Unified GaiaNet integration branch

This branch starts at the authentic original SEED 2025 GaiaNet history
(`3f23350f1fa07ee577d21f70d0ca37bdad823f44`) and brings in the locally verified
Gaia2.0 v1.0 research backend (`5d1c86b118ac2ed00a66282d438e6eb0a9f4ef4b`)
without changing the original default branch. See the author credits in the
[root README](../README.md). These are genuine original contributions; later
changes are not attributed to the original contributors unless they made them.

## Integrated components

- The original `app.py` Streamlit dashboard keeps the image upload, Gemini/CLIP
  species-identification workflow, and experimental AI tabs. It now offers
  an explicit local atlas link and does not automatically query raw WDPA rows.
  Optional BigQuery metadata check uses locally configured application credentials
  and `GAIANET_BIGQUERY_TABLE`, not a hardcoded service-account path.
- The classic FastAPI + HTML/CSS/JavaScript/WebGL atlas remains available in
  `backend/`. Version 2.0 adds the same-origin React Studio, without removing
  the original Streamlit dashboard or compatibility entrypoints.
- The original `gaianet-ingestor/main.py` becomes a compatibility launcher of
  that same backend. GET / is a health alias; POST /ingest/gbif maps to the
  authenticated, country/date-bounded v1.0 ingestion endpoint. Anonymous root
  POST and the old unfinished WDPA/IUCN routes are not exposed. This is an
  intentional API change, not a drop-in replacement for a deployed Cloud Run service.
- The original `iucn_ingest/iucn_ingest.py` now delegates to the permitted-local
  IUCN reference importer. There is no unauthorized bulk API lookup.
- BigQuery schema/NDJSON support remains available; the actual research workspace
  uses local SQLite. No live cloud migration or deployment was performed.

## Run on Windows without losing your existing import

Stop the Gaia2.0 server first. Clone the integration branch into a NEW directory,
not over your current working copy. The historical repository has a tracked
virtual environment; use a sparse/partial checkout to avoid populating it:

```powershell
cd C:\Users\ajayd\Projects
git clone --filter=blob:none --sparse --single-branch --branch gaia-v2-integration https://github.com/AjayDXavier/GaiaNet.git GaiaNet-integrated
cd GaiaNet-integrated
git sparse-checkout set backend docs sql gaianet-ingestor iucn_ingest
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# If this is the path of your existing data directory, reuse it explicitly.
$env:GAIANET_DATA_DIR = "C:\Users\ajayd\Projects\Gaia2.0\backend\data"
Test-Path (Join-Path $env:GAIANET_DATA_DIR "gaianet.sqlite3")
```

Confirm True before continuing; if your prior GAIANET_DATA_DIR was different,
use that path instead. Back up your stopped database before opening it from
another checkout. Retain your existing environment variables for GBIF and
reference access. Never put tokens in Git or in the example environment file.

```powershell
$env:GAIANET_ENABLE_CLIMATE_LIVE = "true"
.\.venv\Scripts\python.exe -m uvicorn gaianet.api:create_app --factory --reload
```

Open http://127.0.0.1:8000/research/atlas and select your imported job. No new
GBIF download is required. The local app version is 2.0.0 (release candidate); open http://127.0.0.1:8000/research/studio for the unified interface. See [2.0 release and deployment](RELEASE_2_0.md).

### Original Streamlit UI (optional, separate terminal/environment)

From the root of the integration checkout:

```powershell
py -m venv .venv-legacy
.\.venv-legacy\Scripts\python.exe -m pip install -r requirements-legacy.txt
.\.venv-legacy\Scripts\python.exe -m streamlit run app.py
```

The legacy AI panel uses the maintained Google GenAI SDK. Enter a Gemini Developer API key (not an atlas operator token or an IUCN key), click **Check Gemini access**, then choose a listed multimodal text-output model. Listing verifies metadata access only; inference quota and image/JSON compatibility still require a successful explicit identification request. A manual model ID or GAIANET_GEMINI_MODEL is supported if listing is unavailable. The app reports sanitized failure categories without printing provider exception details. Gemini and CLIP are selected explicitly before running image identification. The core dashboard does not import PyTorch or Transformers at startup. Optional local CLIP dependencies are in `requirements-clip.txt`; install/use them only in an approved compatible environment. If Windows Application Control blocks a native library, leave system protection enabled and use the other dashboard features. Gemini sends an image externally only on request. A CLIP label ranking is not verified species identification.

After identifying a candidate with a canonical scientific binomial, click **Explore candidate in research atlas**. Only the candidate name is transferred via a local URL fragment (removed from the current URL on receipt). Enter the operator token in the atlas. **Find matching imports** searches exact reported names in existing imported GBIF jobs without an external request; results are job-scoped. **Look up global IUCN** is a separate opt-in live request and works even when there are no matching local imports. Open a matching job to see its existing all-taxa grid, never a species-specific location layer. No photo, model notes, API key or operator token is transferred. A name match is not a verified photo identification, and no local match is not evidence of absence. No automatic GBIF downloads or IUCN requests occur.
    
**Temporal comparison:** open the Compare section of the atlas and click **Try synthetic demo**, or select two imported jobs with the same country and equal-duration, nonoverlapping windows (earlier first). Only shared, independently retained cells are compared. See [temporal comparison](TEMPORAL_COMPARISON.md).

The legacy startup smoke test verifies the dashboard with both native ML imports blocked. Model downloads, actual Gemini/CLIP live inference and BigQuery are not included in the isolated tests.
Do not treat experimental AI-generated forecasts as a validated ecological analysis.
The user must explicitly initiate any external model request. Run on a private
local machine, not as a public deployment. Set cloud credentials only locally.

### Docker

The legacy ingestor Dockerfile now builds against the shared backend using
the repository root as build context:

```
docker build -f gaianet-ingestor/Dockerfile -t gaianet-integrated .
```

The root Docker ignore file excludes legacy venv, credentials, and data from
the build context. This container configuration is not an actual cloud deployment.
SQLite needs durable storage before a production rollout.

## Security and attribution

A credential-shaped file was tracked by the historical original repository.
It is removed from the integration branch's current tree and ignored going forward.
No secret values were read or transferred. The original history and main branch
remain intact; deletion from this branch does not revoke previously published
credentials. If the historical file contained real keys, revoke/rotate them and
review history cleanup separately. The historical tracked venv is left intact
in the old tree to avoid a massive unrelated history change; sparse checkout
and ignore rules prevent it from being used as the new runtime environment.

All original contributors retain their original Git commit ancestry. The
original default branch and the separate Gaia2.0 backup are not changed by
this integration. No collaborator invitations or review requests are sent.
