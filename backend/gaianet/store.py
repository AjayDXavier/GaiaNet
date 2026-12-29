"""A durable local development store. Cloud deployment will use managed persistence."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, query_json TEXT NOT NULL,
    state TEXT NOT NULL, gbif_key TEXT UNIQUE, doi TEXT, download_link TEXT,
    upstream_status TEXT, error TEXT, archive_sha256 TEXT,
    imported INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS occurrences (
    download_key TEXT NOT NULL, gbif_id TEXT NOT NULL, scientific_name TEXT NOT NULL,
    latitude REAL NOT NULL, longitude REAL NOT NULL, event_date TEXT,
    country_code TEXT NOT NULL, dataset_key TEXT NOT NULL, licence TEXT NOT NULL,
    basis_of_record TEXT NOT NULL,
    PRIMARY KEY(download_key, gbif_id), FOREIGN KEY(download_key) REFERENCES jobs(gbif_key)
);
CREATE INDEX IF NOT EXISTS occurrences_taxon_country
    ON occurrences(scientific_name, country_code);
"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            # Additive migration: previously imported rows stay intact and unresolved.
            # Serialize migration to avoid racing concurrent backend starts.
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(occurrences)")}
            for column in ("reported_species", "reported_species_key"):
                if column not in columns:
                    db.execute(f"ALTER TABLE occurrences ADD COLUMN {column} TEXT")
            db.execute("""CREATE INDEX IF NOT EXISTS occurrences_job_species
                ON occurrences(download_key, reported_species, reported_species_key)""")
            db.execute("""CREATE INDEX IF NOT EXISTS occurrences_job_species_key
                ON occurrences(download_key, reported_species_key, reported_species)""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def public(row):
        if row is None:
            return None
        result = dict(row)
        result["query"] = json.loads(result.pop("query_json"))
        result.pop("fingerprint")
        return result

    def reserve(self, query: dict) -> tuple[dict, bool]:
        canonical = json.dumps(query, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        now = utc_now()
        with self.connect() as db:
            cursor = db.execute(
                """INSERT OR IGNORE INTO jobs
                (id, fingerprint, query_json, state, created_at, updated_at)
                VALUES (?, ?, ?, 'submitting', ?, ?)""",
                (uuid.uuid4().hex, fingerprint, canonical, now, now),
            )
            row = db.execute("SELECT * FROM jobs WHERE fingerprint = ?", (fingerprint,)).fetchone()
            return self.public(row), cursor.rowcount == 1

    def get(self, job_id: str) -> dict | None:
        with self.connect() as db:
            return self.public(db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())

    def list(self, limit: int = 100) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,))
            return [self.public(row) for row in rows]

    def transition(self, job_id: str, allowed: tuple[str, ...], state: str, **fields) -> bool:
        allowed_fields = {"gbif_key", "doi", "download_link", "upstream_status", "error", "archive_sha256"}
        if not set(fields) <= allowed_fields:
            raise ValueError("Invalid state transition fields")
        values = {"state": state, "updated_at": utc_now(), **fields}
        assignments = ", ".join(f"{column} = ?" for column in values)
        placeholders = ", ".join("?" for _ in allowed)
        with self.connect() as db:
            result = db.execute(
                f"UPDATE jobs SET {assignments} WHERE id = ? AND state IN ({placeholders})",
                (*values.values(), job_id, *allowed),
            )
            return result.rowcount == 1

    def import_occurrences(self, job: dict, rows, sha256: str) -> None:
        key = job["gbif_key"]
        imported = rejected = duplicates = 0
        with self.connect() as db:
            for row in rows:
                if row is None:
                    rejected += 1
                    continue
                if row["country_code"] != job["query"]["country"]:
                    rejected += 1
                    continue
                cursor = db.execute(
                    """INSERT OR IGNORE INTO occurrences
                    (download_key, gbif_id, scientific_name, latitude, longitude, event_date,
                    country_code, dataset_key, licence, basis_of_record, reported_species, reported_species_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (key, row["gbif_id"], row["scientific_name"], row["latitude"],
                     row["longitude"], row["event_date"], row["country_code"],
                     row["dataset_key"], row["licence"], row["basis_of_record"],
                     row.get("reported_species"), row.get("reported_species_key")),
                )
                if cursor.rowcount:
                    imported += 1
                else:
                    duplicates += 1
            cursor = db.execute(
                """UPDATE jobs SET state='imported', imported=?, rejected=?, duplicates=?,
                archive_sha256=?, updated_at=?, error=NULL WHERE id=? AND state='importing'""",
                (imported, rejected, duplicates, sha256, utc_now(), job["id"]),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Import job was not claimed")

    def summary(self, limit: int = 50) -> dict:
        with self.connect() as db:
            count = db.execute("SELECT COUNT(DISTINCT gbif_id) FROM occurrences").fetchone()[0]
            rows = db.execute(
                """SELECT scientific_name, country_code, COUNT(DISTINCT gbif_id) AS records
                FROM occurrences GROUP BY scientific_name, country_code
                ORDER BY records DESC, scientific_name LIMIT ?""", (limit,)
            )
            return {"distinct_occurrence_records": count, "groups": [dict(row) for row in rows],
                    "interpretation": "Occurrence records are observations or specimens, not population counts."}

    def export_rows(self, job_id: str):
        with self.connect() as db:
            rows = db.execute(
                """SELECT o.download_key, o.gbif_id, o.scientific_name, o.latitude, o.longitude,
                o.event_date, o.country_code, o.dataset_key, o.licence, o.basis_of_record,
                j.doi AS download_doi, j.archive_sha256, j.updated_at AS imported_at
                FROM occurrences o JOIN jobs j ON o.download_key = j.gbif_key
                WHERE j.id = ? AND j.state = 'imported' ORDER BY o.gbif_id""", (job_id,)
            )
            for row in rows:
                yield dict(row)
