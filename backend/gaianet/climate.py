"""Opt-in, one retained coarse cell at a time. Never send occurrence locations."""
from datetime import date, timedelta
import json
import math
import threading
import time

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .evidence import imported_job, provenance
from .spatial import observation_grid
from .store import utc_now

URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
SOURCE = "https://power.larc.nasa.gov/"
PARAMETERS = {"T2M": "°C", "RH2M": "%", "PRECTOTCORR": "mm/day"}
LIMITATION = ("NASA POWER gridded daily weather context at the coarse cell center, not field "
              "measurements, individual organism exposure, a climate trend, or causal evidence. "
              "UTC days span the query dates, not verified occurrence timestamps. Missing days "
              "are not zero. No ecological risk or population estimate is inferred.")


class ClimateError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class ClimateQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    west: int = Field(ge=-180, le=179, strict=True)
    south: int = Field(ge=-90, le=89, strict=True)


def dates(start, end):
    if not 0 <= (end-start).days <= 366:
        raise ClimateError("Date range must be at most 367 inclusive days", 422)
    return [start+timedelta(days=i) for i in range((end-start).days+1)]


def parse_daily(payload, start, end):
    try:
        series = payload["properties"]["parameter"]
        if not isinstance(series, dict):
            raise ValueError("Invalid parameter object")
        header = payload["header"]
        if header["time_standard"] != "UTC":
            raise ValueError("Unexpected time standard")
        fill = header["fill_value"]
        if type(fill) not in (int,float) or not math.isfinite(fill):
            raise ValueError("Invalid fill value")
        result = []
        for day in dates(start,end):
            row = {"date":day.isoformat()}
            for p in PARAMETERS:
                values = series[p]
                if not isinstance(values, dict):
                    raise ValueError("Invalid daily series")
                v = values.get(day.strftime("%Y%m%d"))
                if v is None or v == fill or v == -999:
                    row[p] = None
                elif type(v) not in (float,int) or not math.isfinite(v):
                    raise ValueError("Invalid daily value")
                elif (p=="RH2M" and not 0<=v<=100) or (p=="PRECTOTCORR" and v<0):
                    raise ValueError("Invalid physical range")
                else:
                    row[p] = v
            result.append(row)
        return result
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError) as exc:
        raise ClimateError("Malformed or unexpected NASA POWER data") from exc


def summarize(rows):
    stats = {}
    for p,unit in PARAMETERS.items():
        vals = [r[p] for r in rows if r[p] is not None]
        complete = len(vals)==len(rows)
        stats[p] = {"unit":unit,"valid_days":len(vals),"missing_days":len(rows)-len(vals),
                    "mean_on_available_days":round(sum(vals)/len(vals),3) if vals else None,
                    "minimum":min(vals) if vals else None,"maximum":max(vals) if vals else None}
        if p=="PRECTOTCORR":
            stats[p]["total_mm_complete_period"] = round(sum(vals),3) if complete and vals else None
    return stats


class PowerClient:
    def __init__(self, transport=None, interval=1.0):
        self._http = httpx.Client(transport=transport, timeout=httpx.Timeout(25,connect=8),
                                  follow_redirects=False, trust_env=False)
        self._lock = threading.Lock()
        self._last = 0.0
        self._interval = interval

    def close(self):
        self._http.close()

    def daily(self, lon, lat, start, end):
        dates(start,end)
        params = {"parameters":",".join(PARAMETERS),"community":"AG",
                  "longitude":lon,"latitude":lat,"start":start.strftime("%Y%m%d"),
                  "end":end.strftime("%Y%m%d"),"format":"JSON","time-standard":"UTC"}
        try:
            if not self._lock.acquire(blocking=False):
                raise ClimateError("Another climate request is running; retry later",429)
            try:
                time.sleep(max(0,self._last+self._interval-time.monotonic()))
                self._last = time.monotonic()
                with self._http.stream("GET",URL,params=params,headers={"Accept":"application/json"}) as r:
                    if r.status_code==429:
                        raise ClimateError("NASA POWER rate limited the request; retry later",429)
                    if r.status_code!=200:
                        raise ClimateError("NASA POWER did not return a successful daily response")
                    body=bytearray()
                    for chunk in r.iter_bytes():
                        body.extend(chunk)
                        if len(body)>1024*1024:
                            raise ClimateError("NASA POWER response exceeds the size limit")
                payload=json.loads(body)
            finally:
                self._lock.release()
        except (httpx.HTTPError,ValueError,UnicodeError) as exc:
            raise ClimateError("NASA POWER request failed") from exc
        return parse_daily(payload,start,end)


def climate_context(store, job_id, query, power):
    job=imported_job(store,job_id)
    grid=observation_grid(store,job_id,west=query.west,south=query.south,
                          east=query.west+1,north=query.south+1,limit=1)
    if not grid["features"]:
        raise ClimateError("Select a retained all-taxa grid cell",409)
    start=date.fromisoformat(job["query"]["start_date"])
    end=date.fromisoformat(job["query"]["end_date"])
    lon,lat=query.west+.5,query.south+.5
    rows=power.daily(lon,lat,start,end)
    return {"mode":"live_coarse_cell","gbif":provenance(job),
            "cell":{"west":query.west,"south":query.south,"center":[lon,lat]},
            "period":{"start":start.isoformat(),"end":end.isoformat(),"time_standard":"UTC"},
            "source":{"provider":"NASA POWER","url":SOURCE,"endpoint":URL,"community":"AG",
                      "retrieved_at":utc_now(),"parameters":PARAMETERS},
            "series":rows,"summary":summarize(rows),"stored":False,"interpretation":LIMITATION}
