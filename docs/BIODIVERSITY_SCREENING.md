# Biodiversity evidence screening — 0.8.0

The evidence screening panel has two independent actions. Review data quality uses the
selected imported GBIF job only. It partitions reported names into eligible name/key
candidates, conflicting keys, missing/incomplete keys and names sharing a key. Counts
of associated records and job-wide dominant dataset share are descriptive reporting
diagnostics, not ecological abundance or measured sampling effort.

Optional local Red List screening requires an IUCN CSV snapshot that you are authorized
to store **and analyze internally**. Follow [reference data](REFERENCE_DATA.md).
No API key confers bulk data rights. A single live assessment lookup remains available
without bulk calls. Load IUCN snapshots, choose a release and run screening.
Only a single eligible canonical reported name with one latest global assessment in the
selected snapshot receives its existing category; missing/ambiguous and ineligible
names stay separate. Zero matching candidates does not mean zero threatened species.
CR/EN/VU counts are an exact-name **candidate** subtotal of the global categories,
not a local risk score. Results include aggregate reported names and associated record
counts per category, source citation and batch hash. No individual observations,
risk surface, verified taxonomic crosswalk or derived data persistence.

API (operator-gated and no-store):
- GET /v1/research/jobs/{job_id}/quality
- POST /v1/research/jobs/{job_id}/red-list-screen with {"batch_id":"..."}.

Test data is artificial and used only in automated tests; never import fixtures as a
real snapshot. No reference access is needed for the job-only quality diagnostic
beyond the existing internal research access flag and token.
