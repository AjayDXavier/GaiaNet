from .dwca import read_occurrences
from .gbif import GBIFClient, GBIFError, check_download_url
from .models import GBIFQuery
from .settings import Settings
from .store import Store


class JobNotFound(Exception):
    pass


class StateConflict(Exception):
    pass


class IngestionService:
    def __init__(self, settings: Settings, store: Store, client: GBIFClient):
        self.settings = settings
        self.store = store
        self.client = client

    def get(self, job_id):
        job = self.store.get(job_id)
        if job is None:
            raise JobNotFound()
        return job

    def submit(self, query: GBIFQuery):
        job, is_new = self.store.reserve(query.model_dump(mode="json"))
        if not is_new:
            return job
        try:
            key = self.client.submit(query)
        except GBIFError as exc:
            # A network failure can follow a successful submission. Never blindly retry.
            self.store.transition(job["id"], ("submitting",), "submit_unknown", error=str(exc))
            return self.get(job["id"])
        self.store.transition(job["id"], ("submitting",), "submitted", gbif_key=key,
                              upstream_status="SUBMITTED", error=None)
        return self.get(job["id"])

    def refresh(self, job_id):
        job = self.get(job_id)
        if job["state"] not in {"submitted", "processing"}:
            return job
        metadata = self.client.status(job["gbif_key"])
        status = metadata["status"].upper()
        state = "processing"
        fields = {"upstream_status": status, "error": None}
        if status == "SUCCEEDED":
            link = metadata.get("downloadLink")
            doi = metadata.get("doi")
            if not isinstance(link, str) or not isinstance(doi, str) or not doi.strip():
                raise GBIFError("Completed GBIF download lacks a link or DOI")
            check_download_url(link)
            state = "ready"
            fields.update(doi=doi, download_link=link)
        elif status in {"FAILED", "KILLED", "CANCELLED", "CANCELED", "FILE_ERASED"}:
            state = "failed"
            fields["error"] = f"GBIF download ended with status {status}"
        self.store.transition(job_id, ("submitted", "processing"), state, **fields)
        return self.get(job_id)

    def ingest_archive(self, job_id):
        job = self.get(job_id)
        if job["state"] == "imported":
            return job
        if not self.store.transition(job_id, ("ready",), "importing"):
            raise StateConflict("Download is not ready or another import is in progress")
        try:
            archive = self.settings.data_dir / "raw" / (job["gbif_key"] + ".zip")
            sha = self.client.download(job["download_link"], archive, self.settings.max_archive_bytes)
            rows = read_occurrences(archive, self.settings.max_uncompressed_bytes)
            self.store.import_occurrences(job, rows, sha)
        except GBIFError as exc:
            self.store.transition(job_id, ("importing",), "ready", error=str(exc))
            raise
        except Exception:
            self.store.transition(job_id, ("importing",), "ready", error="Local import failed")
            raise
        return self.get(job_id)
