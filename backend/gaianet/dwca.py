"""Normalize interpreted GBIF occurrence data without extracting archive paths."""
import csv
import io
import math
import zipfile
from pathlib import Path

from .gbif import BASIS, GBIFError
from .reference_models import species_name

REQUIRED = {"gbifID", "scientificName", "decimalLatitude", "decimalLongitude",
            "datasetKey", "license", "basisOfRecord", "eventDate", "countryCode"}


def normalize(row: dict) -> dict | None:
    try:
        gbif_id = row["gbifID"].strip()
        latitude = float(row["decimalLatitude"])
        longitude = float(row["decimalLongitude"])
        name = row["scientificName"].strip()
        dataset_key = row["datasetKey"].strip()
        licence = row["license"].strip()
        basis = row["basisOfRecord"].strip()
        country = row["countryCode"].strip().upper()
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if not (
        gbif_id.isascii() and gbif_id.isdigit() and name and dataset_key and licence
        and math.isfinite(latitude) and math.isfinite(longitude)
        and -90 <= latitude <= 90 and -180 <= longitude <= 180
        and basis in BASIS and len(country) == 2 and country.isascii() and country.isalpha()
    ):
        return None
    if (row.get("occurrenceStatus") or "").upper() == "ABSENT":
        return None
    # Use GBIF's interpreted species-level fields, never strip authorship or
    # guess a binomial from a more specific or higher-rank scientificName.
    try:
        reported_species = species_name(row.get("species") or "")
    except ValueError:
        reported_species = None
    raw_key = (row.get("speciesKey") or "").strip()
    reported_key = (str(int(raw_key)) if raw_key.isascii() and raw_key.isdigit()
                    and len(raw_key) <= 19 and 0 < int(raw_key) <= 2**63 - 1 else None)
    return {
        "reported_species": reported_species, "reported_species_key": reported_key,
        "gbif_id": gbif_id, "scientific_name": name,
        "latitude": latitude, "longitude": longitude,
        "event_date": row.get("eventDate") or None,
        "country_code": country, "dataset_key": dataset_key,
        "licence": licence, "basis_of_record": basis,
    }


def read_occurrences(path: Path, max_uncompressed_bytes: int):
    """Yield validated rows (None for rejected rows), keeping memory use bounded."""
    try:
        with zipfile.ZipFile(path) as archive:
            candidates = [entry for entry in archive.infolist() if entry.filename == "occurrence.txt"]
            if len(candidates) != 1:
                raise GBIFError("DWCA must contain exactly one occurrence.txt file")
            entry = candidates[0]
            if entry.file_size > max_uncompressed_bytes:
                raise GBIFError("DWCA occurrence table exceeds configured size limit")
            with archive.open(entry) as binary:
                with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream, delimiter="\t")
                    if not REQUIRED.issubset(set(reader.fieldnames or [])):
                        raise GBIFError("DWCA occurrence table is missing required columns")
                    for row in reader:
                        yield normalize(row)
    except (zipfile.BadZipFile, UnicodeError, csv.Error, OSError, RuntimeError) as exc:
        raise GBIFError("Invalid or unreadable Darwin Core Archive") from exc
