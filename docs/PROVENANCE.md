# GaiaNet original project and migration notes

The original [GaiaNet repository](https://github.com/AjayDXavier/GaiaNet) is the authoritative
record of the original SEED 2025 project and its contributors. The audit examined
the main branch ending at [3f23350](https://github.com/AjayDXavier/GaiaNet/commit/3f23350f1fa07ee577d21f70d0ca37bdad823f44).

This checkpoint is new implementation code informed by both contributors' original work. It
is not a claim to a GitHub fork or a copy of the original commit history. The original repo
has not been changed.

## Original work carried forward

| Original contribution | Attribution and original source | Continuation |
|---|---|---|
| Gemini hybrid biodiversity workflow | Ajay — [1decc9b](https://github.com/AjayDXavier/GaiaNet/commit/1decc9b557e52d31e3ef92e2f256cd22717ab755) | Preserve species identification, ecosystem analysis, and conservation decision support as future modules; ground them in validated evidence. |
| GBIF occurrence ingestion | Divya — [e866760](https://github.com/AjayDXavier/GaiaNet/commit/e8667602a22f4fe8da12f3678d0797f04d305bae) | Retain DWCA requests, recent event windows, geographical filters, basis of record, and environment-based configuration. Complete asynchronous polling and import. |
| Cloud Run ingestion server | Divya — [ae250de](https://github.com/AjayDXavier/GaiaNet/commit/ae250de5a572b3ebfedfe4f9794ac0be641fdd4b) | Retain the service boundary and PORT contract; migrate to a typed FastAPI API. |
| Container/dependency configuration | Divya — [ffeb5f2](https://github.com/AjayDXavier/GaiaNet/commit/ffeb5f28abf5ddabe5c4de26f0dc72465d027d56) | Small backend-only container, non-root user, and CI. |
| IUCN ingestion | Divya — [44daddb](https://github.com/AjayDXavier/GaiaNet/commit/44daddb764f1f280eeaca50498f618563c5b1a7e) | Implemented: operator-only v4 lookups and authorised reference snapshots. Taxonomic crosswalks remain next. |
| BigQuery connectivity | Divya — [2954256](https://github.com/AjayDXavier/GaiaNet/commit/2954256df2c9c1203c3aba75d6fc85d3dae3ae71) | Keep BigQuery as the analytics warehouse rather than discard the existing GCP design. |

## Repository migration

The original main tree tracks a virtual environment and a file named
`.streamlit/secrets.toml`. All credentials that were present in any public history should
be revoked or rotated before migrating history; the source repository should be cleaned
through a separately authorized operation.

This checkpoint intentionally excludes the tracked environment, secrets files, API tokens,
cloud identifiers, and unrelated legacy assets. It keeps direct provenance links instead
of manufacturing or falsely reattributing historical Git commits. To preserve the exact
commit history, a maintainer must first decide on a safe import/fork process after the
credential issues are addressed. A history rewrite changes commit hashes; preserve the
original repository as a separate record.

## Development status

- GBIF API submission, status, archive retrieval, and BigQuery export are implemented.
- The full GBIF lifecycle was exercised with mock responses. Payload compatibility, archive
  structure variations, and cloud service connectivity still require authorized live
  end-to-end verification.
- IUCN and Protected Planet adapters and licensed local snapshot import are implemented
  and tested with synthetic fixtures, not live accounts.
- Managed GCS/BigQuery loading, harmonised taxonomy, geospatial frontend, ML and forecasting
  are not yet implemented/deployed. See [reference-data guidance](REFERENCE_DATA.md).
- The local archive importer validates the current interpreted GBIF occurrence.txt format.
  It preserves event dates as text because date ranges and partial dates are valid.
- Distinguish occurrence record frequency, observation effort and population counts.
  Never present AI-generated or synthetic counts as field measurements.
