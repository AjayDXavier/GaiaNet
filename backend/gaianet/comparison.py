"""Read-only, equal-window comparison of independently retained all-taxa cells."""
from pydantic import BaseModel, ConfigDict, Field

from .evidence import imported_job, provenance
from .models import GBIFQuery
from .service import StateConflict
from .spatial import GRID_SQL, MIN_NAMES, MIN_RECORDS

LIMITATION = (
    "These are differences in reported occurrence activity and reported names, not population, "
    "abundance, verified richness, ecological trends or conservation effectiveness. Equal country "
    "and calendar duration do not establish equal sampling effort, season, taxonomy, datasets or "
    "data completeness. Only cells independently retained in BOTH jobs are compared; other cells "
    "are omitted, not zero. No individual points, species-specific spatial filters or restricted "
    "reference data are returned. Thresholds do not guarantee anonymity."
)
METRICS = ("delta_records", "delta_names", "delta_dataset_share_pp")


class ComparisonQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline_job_id: str = Field(min_length=1, max_length=64)
    followup_job_id: str = Field(min_length=1, max_length=64)
    limit: int = Field(500, ge=1, le=1000)
    offset: int = Field(0, ge=0, le=64800)


def comparable_windows(baseline, followup):
    if baseline["id"] == followup["id"]:
        raise StateConflict("Choose two different imported jobs")
    try:
        # Older incomplete query metadata cannot establish comparable windows.
        queries = [job["query"] for job in (baseline, followup)]
        if any(not isinstance(q, dict) or not all(q.get(k) for k in
                   ("country", "start_date", "end_date")) for q in queries):
            raise ValueError()
        a, b = [GBIFQuery.model_validate(q) for q in queries]
    except ValueError:
        raise StateConflict("Both jobs need valid country and date-window provenance") from None
    if a.country != b.country:
        raise StateConflict("Compare imports from the same country")
    if a.end_date >= b.start_date:
        raise StateConflict("Baseline dates must end before the follow-up begins; no overlapping windows")
    duration = (a.end_date - a.start_date).days + 1
    if duration != (b.end_date - b.start_date).days + 1:
        raise StateConflict("Choose equal-duration calendar windows (inclusive dates)")
    return duration


def paired_feature(row):
    w, s = row["west"], row["south"]
    a, b = row["baseline_records"], row["followup_records"]
    na, nb = row["baseline_names"], row["followup_names"]
    sa = row["baseline_dominant"] / a
    sb = row["followup_dominant"] / b
    return {"type": "Feature", "id": f"{w}:{s}",
            "geometry": {"type": "Polygon", "coordinates": [[
                [w, s], [w+1, s], [w+1, s+1], [w, s+1], [w, s]]]},
            "properties": {"baseline_records": a, "followup_records": b,
                           "delta_records": b-a,
                           "baseline_names": na, "followup_names": nb,
                           "delta_names": nb-na,
                           "baseline_dataset_share": round(sa, 4),
                           "followup_dataset_share": round(sb, 4),
                           "delta_dataset_share_pp": round((sb-sa)*100, 2)}}


def response_for(rows, baseline, followup, duration, limit, offset, mode):
    # Stream through paired rows. Summary and scale cover the entire comparison,
    # regardless of pagination; neither uses cells outside the retained intersection.
    count = a = b = increases = decreases = equal = 0
    maxima = {key: 0 for key in METRICS}
    page = []
    for row in rows:
        f = paired_feature(row)
        p = f["properties"]
        if offset <= count < offset+limit:
            page.append(f)
        count += 1
        a += p["baseline_records"]; b += p["followup_records"]
        increases += p["delta_records"] > 0
        decreases += p["delta_records"] < 0
        equal += p["delta_records"] == 0
        for metric in METRICS:
            maxima[metric] = max(maxima[metric], abs(p[metric]))
    return {"type": "FeatureCollection", "mode": mode, "features": page,
            "baseline": baseline, "followup": followup,
            "analysis": {"grid_degrees": 1, "min_records_per_cell": MIN_RECORDS,
                         "min_distinct_reported_names_per_cell": MIN_NAMES,
                         "window_days": duration, "shared_cells": count,
                         "baseline_shared_records": a if count else None, "followup_shared_records": b if count else None,
                         "delta_shared_records": b-a if count else None,
                         "cells_with_more_records": increases,
                         "cells_with_fewer_records": decreases,
                         "cells_with_same_records": equal,
                         "max_abs_delta": maxima, "offset": offset, "limit": limit,
                         "next_offset": offset+len(page) if offset+len(page)<count else None},
            "interpretation": LIMITATION}


def compare_jobs(store, query: ComparisonQuery):
    baseline = imported_job(store, query.baseline_job_id)
    followup = imported_job(store, query.followup_job_id)
    duration = comparable_windows(baseline, followup)
    # The existing grid rules run independently inside each CTE. Inner join is
    # essential: no unilateral cells or suppressed counts are disclosed.
    inner = GRID_SQL.format(longitude_filter="west>=? AND west<?")
    sql = f"""WITH baseline AS ({inner}), followup AS ({inner})
        SELECT a.west,a.south,a.records AS baseline_records,b.records AS followup_records,
            a.observed_species_names AS baseline_names,b.observed_species_names AS followup_names,
            a.dominant_source_records AS baseline_dominant,b.dominant_source_records AS followup_dominant
        FROM baseline a JOIN followup b USING(west,south)
        ORDER BY ABS(b.records-a.records) DESC,a.south,a.west"""
    def params(job):
        return (job["gbif_key"], -90, 90, -180, 180, MIN_RECORDS, MIN_NAMES)
    with store.connect() as db:
        rows = db.execute(sql, (*params(baseline), *params(followup)))
        return response_for(rows, provenance(baseline), provenance(followup), duration,
                            query.limit, query.offset, "local_import_comparison")


def demo_comparison():
    """Deterministic fictional cells; no storage, provider data, or live requests."""
    rows = []
    # Deliberately illustrative cells, NOT evidence of observations in these places.
    for i, (west, south) in enumerate([(74,19),(75,19),(77,28),(78,17),(80,13),
                                       (76,10),(88,22),(91,26),(73,18),(77,12)]):
        a = 20 + 5*i
        b = a + (-12, 18, 0, 35, -20, 10, 25, -8, 16, -15)[i]
        rows.append(dict(west=west, south=south, baseline_records=a, followup_records=b,
                         baseline_names=4+i%4, followup_names=3+(i+1)%6,
                         baseline_dominant=a*3//4, followup_dominant=b//2+2))
    # Even demonstration cells respect the published thresholds.
    rows = [r for r in rows if min(r["baseline_records"],r["followup_records"]) >= MIN_RECORDS]
    rows.sort(key=lambda r:(-abs(r["followup_records"]-r["baseline_records"]),r["south"],r["west"]))
    baseline = {"label": "Fictional baseline", "query": {"start_date":"2025-11-01","end_date":"2025-11-02"}}
    followup = {"label": "Fictional follow-up", "query": {"start_date":"2025-11-03","end_date":"2025-11-04"}}
    return response_for(rows, baseline, followup, 2, 100, 0, "synthetic_demo")
