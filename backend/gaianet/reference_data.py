"""Local-only importer for authorized conservation reference data."""
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from .reference_models import RED_LIST_CATEGORIES, ReferenceManifest, country_code, species_name
from .store import utc_now

MAX_INPUT_BYTES = 64 * 1024 * 1024
IUCN_SOURCE = "https://www.iucnredlist.org/"
PP_SOURCE = "https://www.protectedplanet.net/"

SCHEMA = """
CREATE TABLE IF NOT EXISTS reference_batches (
    id TEXT PRIMARY KEY, provider TEXT NOT NULL, release TEXT NOT NULL,
    citation TEXT NOT NULL, permission_reference TEXT NOT NULL,
    fingerprint TEXT NOT NULL UNIQUE, sha256 TEXT NOT NULL,
    imported INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0, imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assessments (
    batch_id TEXT NOT NULL REFERENCES reference_batches(id), assessment_id TEXT NOT NULL,
    scientific_name TEXT NOT NULL, category_code TEXT NOT NULL, scope_code TEXT NOT NULL,
    is_latest INTEGER NOT NULL, year_published INTEGER,
    PRIMARY KEY(batch_id, assessment_id, scope_code)
);
CREATE INDEX IF NOT EXISTS assessments_species
    ON assessments(batch_id, scientific_name, scope_code, is_latest);
CREATE TABLE IF NOT EXISTS protected_parcels (
    batch_id TEXT NOT NULL REFERENCES reference_batches(id), parcel_id TEXT NOT NULL,
    site_id TEXT NOT NULL, site_name TEXT NOT NULL, site_type TEXT NOT NULL,
    status TEXT, management_category TEXT, reported_area_km2 REAL,
    geometry_type TEXT, geometry_json TEXT,
    PRIMARY KEY(batch_id, parcel_id)
);
CREATE TABLE IF NOT EXISTS parcel_countries (
    batch_id TEXT NOT NULL, parcel_id TEXT NOT NULL, country_code TEXT NOT NULL,
    PRIMARY KEY(batch_id, parcel_id, country_code),
    FOREIGN KEY(batch_id, parcel_id) REFERENCES protected_parcels(batch_id, parcel_id)
);
CREATE INDEX IF NOT EXISTS parcel_country_lookup
    ON parcel_countries(batch_id, country_code);
"""


class ReferenceError(ValueError):
    pass


def numeric_id(value):
    raw = str(value).strip()
    # GIS CSV exports may represent integer identifiers with a .0 suffix.
    if re.fullmatch(r"[0-9]+\.0+", raw):
        raw = raw.split(".")[0]
    if not re.fullmatch(r"[0-9]{1,19}", raw) or int(raw) <= 0 or int(raw) > 2**63 - 1:
        raise ValueError("Invalid numeric identifier")
    return str(int(raw))


def optional_area(value):
    if value is None or str(value).strip() in {"", "Not Reported", "Not Applicable", "-999"}:
        return None
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise ValueError("Invalid reported area")
    return n


def optional_text(value, limit=300):
    if value is None or not str(value).strip():
        return None
    result = str(value).strip()
    if len(result) > limit:
        raise ValueError("Text exceeds field limit")
    return result


def normalize_assessment(row):
    name = species_name(row["scientific_name"])
    assessment_id = numeric_id(row["assessment_id"])
    scope = str(row["scope_code"]).strip()
    if not re.fullmatch(r"[0-9]{1,8}", scope):
        raise ValueError("Invalid assessment scope")
    category = str(row["category_code"]).strip().upper()
    if category not in RED_LIST_CATEGORIES:
        raise ValueError("Unknown Red List category")
    latest = str(row["latest"]).strip().lower()
    if latest not in {"true", "false", "1", "0"}:
        raise ValueError("Latest flag must be explicit")
    year = str(row.get("year_published") or "").strip()
    if year and (not re.fullmatch(r"\d{4}", year) or not 1800 <= int(year) <= 2200):
        raise ValueError("Invalid publication year")
    return (assessment_id, name, category, scope, int(latest in {"true", "1"}), int(year) if year else None)


def check_geometry(geometry):
    """Structural GeoJSON validation only; no topological validity or area inference."""
    if geometry is None:
        return None, None
    if not isinstance(geometry, dict):
        raise ValueError("Invalid geometry")
    kind, coords = geometry.get("type"), geometry.get("coordinates")

    def position(point):
        if not isinstance(point, list) or len(point) not in (2, 3):
            raise ValueError("Expected longitude, latitude position")
        if not all(type(z) in (int, float) and math.isfinite(z) for z in point):
            raise ValueError("Non-finite coordinate")
        if not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90):
            raise ValueError("Coordinate outside WGS84 bounds")

    def polygon(rings):
        if not isinstance(rings, list) or not rings:
            raise ValueError("Empty polygon")
        for ring in rings:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("Unclosed or empty polygon ring")
            for p in ring:
                position(p)

    if kind == "Point":
        position(coords)
    elif kind == "Polygon":
        polygon(coords)
    elif kind == "MultiPolygon":
        if not isinstance(coords, list) or not coords:
            raise ValueError("Empty MultiPolygon")
        for rings in coords:
            polygon(rings)
    else:
        raise ValueError("Unsupported geometry type")
    return kind, json.dumps({"type": kind, "coordinates": coords}, separators=(",", ":"), allow_nan=False)


def normalize_parcel(row, legacy_site_type, geometry=None):
    row = {str(k).upper(): v for k, v in row.items()}
    current = row.get("SITE_ID") not in (None, "")
    site_id = numeric_id(row.get("SITE_ID") if current else row.get("WDPAID"))
    parcel_id = optional_text(row.get("SITE_PID") if current else row.get("WDPA_PID"), 100)
    if not parcel_id:
        raise ValueError("Missing parcel identifier")
    name = optional_text(row.get("NAME_ENG") or row.get("NAME"), 400)
    if not name:
        raise ValueError("Missing site name")
    type_value = row.get("SITE_TYPE") or (legacy_site_type if not current else None)
    site_type = str(type_value or "").strip().upper()
    if site_type not in {"PA", "OECM"}:
        raise ValueError("Site type is required; specify explicit legacy site type if applicable")
    raw_iso = str(row.get("ISO3") or "")
    countries = sorted({country_code(c) for c in re.split(r"[;,]", raw_iso) if c.strip()})
    if not countries:
        raise ValueError("Missing country membership")
    status = optional_text(row.get("STATUS"))
    management = optional_text(row.get("IUCN_CAT"))
    area = optional_area(row.get("REP_AREA"))
    geometry_type, geometry_json = check_geometry(geometry)
    return (parcel_id, site_id, name, site_type, status, management, area, geometry_type, geometry_json), countries


def input_rows(raw, extension, manifest):
    if extension == ".csv":
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
        names = reader.fieldnames or []
        fields = set(names)
        if len(fields) != len(names) or (manifest.provider == "protected-planet" and
                                          len({name.upper() for name in names}) != len(names)):
            raise ReferenceError("Duplicate CSV header names")
        if manifest.provider == "iucn":
            if not {"scientific_name", "assessment_id", "category_code", "scope_code", "latest"} <= fields:
                raise ReferenceError("IUCN CSV header does not match the documented normalized schema")
        else:
            canonical = {name.upper() for name in fields}
            if not ({"SITE_ID", "SITE_PID", "SITE_TYPE", "ISO3"} <= canonical or
                    {"WDPAID", "WDPA_PID", "ISO3"} <= canonical and manifest.legacy_site_type):
                raise ReferenceError("Protected Planet CSV is missing identifiers, country, or site type")
        for row in reader:
            if None in row:
                yield None, None
            else:
                yield row, None
    elif extension in {".geojson", ".json"} and manifest.provider == "protected-planet":
        body = json.loads(raw)
        if not isinstance(body, dict) or body.get("type") != "FeatureCollection" or not isinstance(body.get("features"), list):
            raise ReferenceError("Expected a WGS84 GeoJSON FeatureCollection")
        if "crs" in body:
            raise ReferenceError("Reproject to WGS84 longitude/latitude; custom CRS declarations are unsupported")
        for feature in body["features"]:
            if not isinstance(feature, dict) or feature.get("type") != "Feature" or not isinstance(feature.get("properties"), dict):
                yield None, None
            else:
                yield feature["properties"], feature.get("geometry")
    else:
        raise ReferenceError("Use CSV, or GeoJSON for Protected Planet")


class ReferenceStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)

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
        out = dict(row)
        out.pop("permission_reference", None)
        out.pop("fingerprint", None)
        out["source_url"] = IUCN_SOURCE if out["provider"] == "iucn" else PP_SOURCE
        return out

    def import_file(self, path: Path, manifest: ReferenceManifest, *, authorized_storage: bool):
        if not authorized_storage:
            raise ReferenceError("Reference import requires explicit permission to store the source data")
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise ReferenceError("Extract a bounded subset of the source data (maximum 64 MiB)")
        with path.open("rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            raise ReferenceError("Source file exceeds limit")
        digest = hashlib.sha256(raw).hexdigest()
        fingerprint = hashlib.sha256(json.dumps([digest, manifest.model_dump()], sort_keys=True).encode()).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM reference_batches WHERE fingerprint=?", (fingerprint,)).fetchone()
            if existing:
                return self.public(existing)
            batch = uuid.uuid4().hex
            db.execute("""INSERT INTO reference_batches
                (id,provider,release,citation,permission_reference,fingerprint,sha256,imported_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (batch,manifest.provider,manifest.release,manifest.citation,manifest.permission_reference,
                 fingerprint,digest,utc_now()))
            imported = rejected = duplicates = 0
            seen = {}
            for row, geometry in input_rows(raw, path.suffix.lower(), manifest):
                try:
                    if row is None:
                        raise ValueError("Malformed row")
                    if manifest.provider == "iucn":
                        values = normalize_assessment(row)
                        key = (values[0], values[3])
                        full = values
                    else:
                        values, countries = normalize_parcel(row, manifest.legacy_site_type, geometry)
                        key = values[0]
                        full = (values, tuple(countries))
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                    rejected += 1
                    continue
                if key in seen:
                    if seen[key] != full:
                        raise ReferenceError("Conflicting records with the same source identifier; import rolled back")
                    duplicates += 1
                    continue
                seen[key] = full
                if manifest.provider == "iucn":
                    db.execute("INSERT INTO assessments VALUES (?,?,?,?,?,?,?)", (batch, *values))
                else:
                    db.execute("INSERT INTO protected_parcels VALUES (?,?,?,?,?,?,?,?,?,?)", (batch, *values))
                    db.executemany("INSERT INTO parcel_countries VALUES (?,?,?)",
                                   [(batch, key, country) for country in countries])
                imported += 1
            if imported == 0:
                raise ReferenceError("No valid records; import rolled back")
            db.execute("UPDATE reference_batches SET imported=?,rejected=?,duplicates=? WHERE id=?",
                       (imported,rejected,duplicates,batch))
            return self.public(db.execute("SELECT * FROM reference_batches WHERE id=?", (batch,)).fetchone())

    def list(self):
        with self.connect() as db:
            return [self.public(row) for row in db.execute(
                "SELECT * FROM reference_batches ORDER BY imported_at DESC LIMIT 100")]

    def _batch(self, db, batch_id, provider):
        row = db.execute("SELECT * FROM reference_batches WHERE id=? AND provider=?",
                         (batch_id, provider)).fetchone()
        return self.public(row) if row else None

    def species(self, batch_id, name):
        with self.connect() as db:
            batch = self._batch(db, batch_id, "iucn")
            if batch is None:
                return None
            rows = list(db.execute("""SELECT assessment_id,scientific_name,category_code,scope_code,year_published
                FROM assessments WHERE batch_id=? AND scientific_name=? AND scope_code='1' AND is_latest=1
                ORDER BY assessment_id""", (batch_id, species_name(name))))
            return {"batch": batch, "match_status": "matched" if len(rows) == 1 else
                    "ambiguous" if rows else "not_found", "assessment": dict(rows[0]) if len(rows) == 1 else None,
                    "interpretation": "Exact canonical name match to a latest global assessment; not a population estimate."}

    def country_summary(self, batch_id, country):
        with self.connect() as db:
            batch = self._batch(db, batch_id, "protected-planet")
            if batch is None:
                return None
            country = country_code(country)
            groups = db.execute("""SELECT p.site_type, COUNT(DISTINCT p.site_id) AS sites,
                COUNT(*) AS parcels, SUM(CASE WHEN geometry_type IN ('Polygon','MultiPolygon') THEN 1 ELSE 0 END) AS polygon_features
                FROM protected_parcels p JOIN parcel_countries c USING(batch_id,parcel_id)
                WHERE p.batch_id=? AND c.country_code=? GROUP BY p.site_type ORDER BY p.site_type""",
                (batch_id, country))
            return {"batch": batch, "country": country, "groups": [dict(r) for r in groups],
                    "interpretation": "Counts in this imported snapshot only; PA and OECM are separate. "
                                      "Not a coverage-area estimate; overlap and boundaries are not analyzed."}
