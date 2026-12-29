# Internal research report — 0.9.0

Generate a whole-job GBIF-only report from the atlas, independent of the currently
visible grid extent. The report contains job ID, download key and DOI, archive SHA-256,
query scope, import counts, software/schema version, generation time, reported-name/key
reconciliation, contributing datasets and concentration, retained cell counts and job-record
share, and up to ten most-reported names. It does not include individual occurrence data,
cell or polygon geometries, source credentials, or external reference and weather results.

Click **Generate report** to preview plain Markdown. Download Markdown or JSON.
JSON is a fresh on-demand report; its generation timestamp may differ from the preview.
Nothing is stored by the backend. These are internal working notes, not a determination of
conservation risk or a publication-ready research paper. Verify source licenses, attribution
and disclosure conditions before sharing. The GBIF download DOI is a provenance reference,
not an override of underlying data licensing.

API: operator-gated GET /v1/research/jobs/{job_id}/report?format=json (default)
or format=markdown. The report uses the complete imported job, not a spatial subset.
