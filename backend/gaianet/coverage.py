"""Internal occurrence-to-polygon screening for one authorized reference snapshot."""
import json
import math
from collections import Counter

import numpy as np
import pycountry
import shapely
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import shape, box
from shapely.errors import GEOSException
from shapely.strtree import STRtree

from .evidence import imported_job, provenance

# Bounded development analysis. No geometry, site IDs, individual records,
# species-specific spatial subsets or per-cell intersection counts are returned.
MAX_PARCELS = 10000
MAX_VERTICES = 2_000_000
MAX_RECORDS = 1_000_000
CHUNK_SIZE = 256
INCLUDED_STATUS = frozenset({"designated", "established", "inscribed", "adopted"})
TYPES = ("PA", "OECM")
METHOD = "WGS84 planar point covered_by validated polygon; boundary inclusive"
LIMITATION = (
    "Matches are to usable boundary parcels in one selected snapshot, not protection "
    "at the observation date, national land/sea coverage, population estimates, or "
    "evidence of conservation effectiveness. A non-match is not proof of an unprotected "
    "location: snapshot scope, skipped parcels, coordinate uncertainty, and reporting "
    "bias can affect the result. PA and OECM are separate; overlaps are counted once."
)


class CoverageError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


class CoverageQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: str = Field(min_length=1, max_length=64)


def usable_polygon(geometry_json):
    """Validate topology; reject ambiguous wraparound/polar components instead of repairing them."""
    try:
        obj = json.loads(geometry_json)
        geom = shapely.force_2d(shape(obj))
        if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty or not geom.is_valid:
            return None, "invalid_topology"
        components = (geom,) if geom.geom_type == "Polygon" else geom.geoms
        for poly in components:
            x0, y0, x1, y1 = poly.bounds
            if not all(math.isfinite(n) for n in (x0, y0, x1, y1)) or x0 < -180 or x1 > 180 or y0 < -90 or y1 > 90:
                return None, "invalid_topology"
            # Treat unsplit antimeridian/very wide or polar components as ambiguous
            # under this explicitly planar MVP. Split dateline components are allowed.
            if x1 - x0 >= 180 or y0 <= -90 or y1 >= 90:
                return None, "unsupported_extent"
            for ring in (poly.exterior, *poly.interiors):
                coords = ring.coords
                if any(abs(a[0] - b[0]) > 180 for a, b in zip(coords, coords[1:])):
                    return None, "unsupported_extent"
        return geom, None
    except (ValueError, TypeError, KeyError, AttributeError, GEOSException):
        return None, "invalid_topology"


def country_for_job(job):
    country = pycountry.countries.get(alpha_2=job["query"]["country"])
    if not country:
        raise CoverageError("The GBIF job country does not have a supported ISO-3166 alpha-3 code")
    return country.alpha_3


def load_polygons(references, batch_id, country):
    per_type = {t: Counter({"parcels": 0, "usable_polygons": 0, "excluded_status": 0,
                           "point_only": 0, "missing_geometry": 0, "invalid_topology": 0,
                           "unsupported_extent": 0}) for t in TYPES}
    polygons = {t: [] for t in TYPES}
    parcel_count = vertices = 0
    with references.connect() as db:
        batch = references._batch(db, batch_id, "protected-planet")
        if not batch:
            raise CoverageError("Protected Planet reference batch not found", 404)
        rows = db.execute("""SELECT p.site_type,p.status,p.geometry_type,p.geometry_json
            FROM protected_parcels p JOIN parcel_countries c USING(batch_id,parcel_id)
            WHERE p.batch_id=? AND c.country_code=? ORDER BY p.parcel_id""", (batch_id,country))
        for row in rows:
            parcel_count += 1
            if parcel_count > MAX_PARCELS:
                raise CoverageError("Reference subset exceeds the development parcel limit; prepare an authorized smaller subset",422)
            t = row["site_type"]
            if t not in TYPES:
                raise CoverageError("Reference snapshot contains an unsupported site type",422)
            quality = per_type[t]
            quality["parcels"] += 1
            if (row["status"] or "").strip().casefold() not in INCLUDED_STATUS:
                quality["excluded_status"] += 1
                continue
            if row["geometry_type"] == "Point":
                quality["point_only"] += 1
                continue
            if not row["geometry_json"]:
                quality["missing_geometry"] += 1
                continue
            geom, problem = usable_polygon(row["geometry_json"])
            if problem:
                quality[problem] += 1
                continue
            vertices += int(shapely.get_num_coordinates(geom))
            if vertices > MAX_VERTICES:
                raise CoverageError("Reference subset exceeds the development geometry limit; prepare an authorized smaller subset",422)
            polygons[t].append(geom)
            quality["usable_polygons"] += 1
    if not parcel_count:
        raise CoverageError("The selected reference batch has no parcels associated with the GBIF job country")
    if not any(polygons.values()):
        raise CoverageError("No usable designated/established/inscribed/adopted polygon boundaries in the selected country snapshot")
    return batch, polygons, {k: dict(v) for k,v in per_type.items()}


def evaluated_coordinate(lon, lat):
    return (type(lon) in (int,float) and type(lat) in (int,float) and
            math.isfinite(lon) and math.isfinite(lat) and -180 < lon < 180 and -90 < lat < 90)


def classify_chunks(chunks, polygons):
    """Count records (not unique coordinates); PA/OECM overlaps are deduplicated per record."""
    if not any(polygons.values()):
        raise CoverageError("No usable boundaries to analyze")
    trees = {t: STRtree(polygons[t]) if polygons[t] else None for t in TYPES}
    partition = Counter({"pa_match_only": 0, "oecm_match_only": 0, "both_match": 0,
                         "no_match_in_usable_snapshot": 0, "not_evaluated": 0})
    total = 0
    for chunk in chunks:
        total += len(chunk)
        if total > MAX_RECORDS:
            raise CoverageError("The job exceeds the development analysis record limit",422)
        if len(chunk) > CHUNK_SIZE:
            raise CoverageError("Unexpected analysis chunk size",422)
        valid = [(lon,lat) for lon,lat in chunk if evaluated_coordinate(lon,lat)]
        partition["not_evaluated"] += len(chunk)-len(valid)
        if not valid:
            continue
        points = shapely.points(valid)
        masks = {}
        for t in TYPES:
            mask = np.zeros(len(valid),dtype=bool)
            if trees[t] is not None:
                # Query point covered_by polygon, not intersects bbox; masks
                # eliminate overlap duplication without emitting match identities.
                result = trees[t].query(points,predicate="covered_by")
                mask[result[0]] = True
            masks[t] = mask
        pa,oecm = masks["PA"],masks["OECM"]
        partition["pa_match_only"] += int(np.count_nonzero(pa & ~oecm))
        partition["oecm_match_only"] += int(np.count_nonzero(oecm & ~pa))
        partition["both_match"] += int(np.count_nonzero(pa & oecm))
        partition["no_match_in_usable_snapshot"] += int(np.count_nonzero(~(pa | oecm)))
    evaluated = total-partition["not_evaluated"]
    matched = partition["pa_match_only"]+partition["oecm_match_only"]+partition["both_match"]
    return {"records": total,"evaluated_records": evaluated,
            **dict(partition),"matched_any": matched,
            "matched_share_of_evaluated": round(matched/evaluated,6) if evaluated else None,
            "evaluated_site_types": [t for t in TYPES if trees[t] is not None]}


def coverage(store, references, job_id, batch_id):
    job = imported_job(store,job_id)
    if job["imported"] > MAX_RECORDS:
        raise CoverageError("The job exceeds the development analysis record limit",422)
    country = country_for_job(job)
    batch,polygons,quality = load_polygons(references,batch_id,country)
    with store.connect() as db:
        cursor = db.execute("SELECT longitude,latitude FROM occurrences WHERE download_key=?",(job["gbif_key"],))
        result = classify_chunks(iter(lambda: cursor.fetchmany(CHUNK_SIZE),[]),polygons)
    if result["records"] != job["imported"]:
        raise CoverageError("Imported job record count no longer matches its stored observations")
    return {"mode":"authorized_snapshot","gbif":provenance(job),"reference":batch,
            "country_iso3":country,"geometry_quality":quality,"analysis":result,
            "method":METHOD,"included_statuses":sorted(INCLUDED_STATUS),
            "stored":False,"interpretation":LIMITATION}


def synthetic_demo():
    """Artificial geometry and records, never combined with a real job or reference database."""
    polygons = {"PA":[box(0,0,4,4),box(1,1,3,3)],"OECM":[box(2,2,6,6)]}
    points = [(1,1),(3,3),(5,5),(8,8),(0,0),(2,2),(4,1),(6,6)]
    return {"mode":"synthetic_demo","gbif":None,"reference":None,"country_iso3":None,
            "geometry_quality":None,"analysis": classify_chunks([points],polygons),
            "method":METHOD,"included_statuses":sorted(INCLUDED_STATUS),"stored":False,
            "interpretation":"SYNTHETIC TEST ONLY. Artificial polygons and records; no actual conservation data. "+LIMITATION}
