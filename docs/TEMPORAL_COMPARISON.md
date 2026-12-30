# GaiaNet v1.2 · Temporal observation comparison

## Purpose

Compare reporting activity across two already-imported GBIF Darwin Core archives. This is a local, descriptive research tool, not a population, richness, conservation-effectiveness or trend estimator. The original photo dashboard and research atlas continue to work independently, including the candidate name handoff.

## Run the comparison

1. Open `http://127.0.0.1:8000/research/atlas`, enter the existing operator token and choose **Compare**.
2. **Try synthetic demo** displays a fictional pair of observation windows; no external service or local GBIF dataset is used. The demo is visibly labeled and never included in a real research report.
3. For real evidence, select **Load job choices** or paste the imported job IDs. Baseline must be earlier. Both jobs must have the same country, valid explicit dates, equal inclusive calendar duration and nonoverlapping windows.
4. Click **Compare imports**. View shared-cell record counts, later-minus-earlier differences, and the signed 3D comparison globe. Change the metric to record difference, reported-name difference or dominant-dataset-share difference (percentage points). Select a cell to inspect its paired values. The table remains available without WebGL. Pages are ordered by absolute record difference, then latitude/longitude; the color scale and totals are calculated across all shared cells.

If only one imported job exists, the demo is available. No second download is automatically submitted. To compare actual data, explicitly request and import a second compatible job using the documented authenticated GBIF pipeline. For the existing India 2025-11-01 through 2025-11-02 example, one candidate follow-up window is 2025-11-03 through 2025-11-04. This is not a recommendation that those days represent ecological change.

## API

Both endpoints require the existing internal research operator authorization; neither requires live ingestion or a live IUCN/GBIF key.

- `POST /v1/research/compare`: body contains `baseline_job_id`, `followup_job_id`, optional `limit` (1–1000, default 500), and optional `offset` (0–64800). Returns the two source manifests and DOI information, shared-cell GeoJSON features, paired values, signed differences, full-intersection summary and pagination metadata. Incompatible jobs are rejected (409), missing jobs return 404.
- `GET /v1/research/compare/demo`: returns distinctly labeled synthetic GeoJSON with no real DOI or job ID.

## Interpretation and disclosure

- Each source independently uses the existing 1° grid rule (at least 10 occurrence records and 3 distinct reported scientific names per cell). Only cells meeting those criteria in **both** jobs are joined. Unilateral or suppressed cells are not returned, and are not treated as zeros. No common cells means no estimated difference. No exact point, species-specific layer, inferred range, or restricted reference data is exposed.
- Signed differences equal follow-up minus baseline. Blue is negative; gray is zero; amber is positive. Relief height represents absolute magnitude, not terrain or ecological health. Dataset share is a reporting-bias indicator, not sampling effort. Neither count changes nor name differences imply species gain/loss, abundance, trend or extinction risk.
- Same country and equal duration do not guarantee equal sampling effort, seasons, observation sources, taxonomy, spatial coverage, or data completeness. Job windows are selected query metadata, not confirmed biological survey periods. GBIF event dates and data quality can still vary. Overlapping imports should not be summed.
- Thresholds do not guarantee anonymity. Review dataset licenses/attribution and sensitive-species safeguards before sharing.
- Comparison is read-only, local, and unpersisted. Existing job reports remain single-job GBIF aggregates.

## Acceptance

Automated fixtures cover authorization, unequal duration, reversed/overlapping windows, cross-country jobs, missing or incomplete jobs, independently suppressed cells, antimeridian/poles, signed metrics, shared-cell summaries, pagination, provenance, synthetic isolation, UI request state, and signed globe geometry. Real comparison still requires two compatible local imports; browser and live provider acceptance are not implied by the fixture tests.
