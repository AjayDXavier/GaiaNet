# Weather context — 0.7.0

The climate panel adds historical daily weather context, **not climate-change detection**.
It retrieves NASA POWER daily point data from the documented [Daily API](https://power.larc.nasa.gov/docs/services/api/temporal/daily/)
using AG community, UTC, and T2M (°C), RH2M (%), PRECTOTCORR (mm/day).

Enable the optional network action in the backend PowerShell session before starting Uvicorn:
`$env:GAIANET_ENABLE_CLIMATE_LIVE = "true"`. No additional API key is used. Keep internal
reference access and the operator token enabled as before. The action sends the center of a
retained 1° all-taxa grid cell and the job's inclusive dates, not exact observations or names.
Choose a cell in the atlas, then **Request weather context**. No background requests or caching.
One request at a time, bounded time, response size, date range and fixed upstream URL.
Missing values (including -999) are rendered as missing; precipitation totals require every day.
Means use available days and expose their denominators. Unavailable data is never interpolated.
Weather may be based on gridded estimates; it does not measure organism exposure, establish
an ecological trend, or identify causality. NASA POWER products can be revised over time.
Source attribution, period, parameters, and retrieval timestamp accompany each response.
Mock-transport tests validate the contract; a live request still needs local verification.

API: authenticated POST `/v1/research/jobs/{job_id}/climate-context`,
body `{"west":78,"south":17}` (whole-degree cell origin). Suppressed or empty cells cannot be queried.
