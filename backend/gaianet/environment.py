"""Opt-in paired weather context; no inferred habitat suitability or risk."""
from datetime import date

from pydantic import Field

from .climate import ClimateError, ClimateQuery, LIMITATION, PARAMETERS, SOURCE, URL, summarize
from .comparison import comparable_windows
from .evidence import imported_job, provenance
from .spatial import observation_grid
from .store import utc_now


class WeatherPairQuery(ClimateQuery):
    baseline_job_id: str = Field(min_length=1, max_length=64)
    followup_job_id: str = Field(min_length=1, max_length=64)


def paired_weather(store, query, power):
    jobs = [imported_job(store, job_id) for job_id in (query.baseline_job_id, query.followup_job_id)]
    duration = comparable_windows(*jobs)
    # Validate BOTH cells and windows before the first upstream request.
    for job in jobs:
        result = observation_grid(store, job["id"], west=query.west, south=query.south,
                                  east=query.west+1, north=query.south+1, limit=1)
        if not result["features"]:
            raise ClimateError("Select a cell independently retained in both imports", 409)
    lon, lat = query.west+.5, query.south+.5
    windows = []
    for job in jobs:
        start, end = (date.fromisoformat(job["query"][k]) for k in ("start_date", "end_date"))
        rows = power.daily(lon, lat, start, end)
        windows.append({"gbif": provenance(job), "period": {"start": start.isoformat(),
                       "end": end.isoformat(), "time_standard": "UTC"},
                       "summary": summarize(rows), "retrieved_at": utc_now()})
    deltas = {}
    for key, field, unit in [("T2M", "mean_on_available_days", "°C"),
                              ("RH2M", "mean_on_available_days", "percentage points"),
                              ("PRECTOTCORR", "total_mm_complete_period", "mm")]:
        a, b = [w["summary"][key] for w in windows]
        complete = all(w["valid_days"] == duration and w[field] is not None for w in (a, b))
        deltas[key] = {"unit": unit, "baseline": a[field], "followup": b[field],
                       "difference": round(b[field]-a[field], 3) if complete else None,
                       "complete_both_windows": complete}
    return {"mode": "live_paired_weather_context", "cell": {"west": query.west,
            "south": query.south, "center": [lon, lat]}, "window_days": duration,
            "baseline": windows[0], "followup": windows[1], "differences": deltas,
            "source": {"provider": "NASA POWER", "url": SOURCE, "endpoint": URL,
                       "parameters": PARAMETERS}, "stored": False,
            "interpretation": LIMITATION + " Differences are descriptive between equal calendar "
            "windows, not climate trends, habitat suitability, or explanations of record changes. "
            "A difference is withheld unless all days are present in both windows for that parameter."}
