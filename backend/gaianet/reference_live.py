"""Bounded operator-initiated lookups against the documented v4 APIs. No persistence."""
from datetime import datetime, timezone
import json
import re
import threading
import time

import httpx

from . import __version__
from .reference_data import IUCN_SOURCE, PP_SOURCE, normalize_assessment, numeric_id, optional_text
from .reference_models import species_name, country_code


class ReferenceUpstreamError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class ReferenceClient:
    def __init__(self, token, base_url, transport=None, interval=1.0):
        self._token = token
        self._base_url = base_url
        self._transport = transport
        self._http = None
        self._lock = threading.Lock()
        self._last_request = 0.0
        self._interval = interval

    def close(self):
        if self._http is not None:
            self._http.close()

    def get(self, route, params=None):
        if not self._token:
            raise ReferenceUpstreamError("Source access is not configured", 503)
        try:
            with self._lock:
                if self._http is None:
                    self._http = httpx.Client(transport=self._transport, follow_redirects=False,
                        timeout=httpx.Timeout(30, connect=8),
                        headers={"Authorization": "Bearer " + self._token, "Accept": "application/json",
                                 "User-Agent": f"GaiaNet/{__version__} (conservation research)"})
                time.sleep(max(0, self._last_request + self._interval - time.monotonic()))
                self._last_request = time.monotonic()
                with self._http.stream("GET", self._base_url + route, params=params) as response:
                    if response.status_code == 404:
                        return None
                    if response.status_code == 429:
                        raise ReferenceUpstreamError("Source is rate limited; wait before another lookup", 429)
                    if response.status_code in (401, 403):
                        raise ReferenceUpstreamError("Source rejected authorization; verify access", 503)
                    if response.status_code != 200:
                        raise ReferenceUpstreamError("Unexpected upstream response")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 4 * 1024 * 1024:
                            raise ReferenceUpstreamError("Reference response exceeds size limit")
                result = json.loads(body)
                if not isinstance(result, dict):
                    raise ReferenceUpstreamError("Malformed upstream response")
                return result
        except (httpx.HTTPError, UnicodeError, ValueError) as exc:
            raise ReferenceUpstreamError("Reference source request failed") from exc


class IUCNClient(ReferenceClient):
    def __init__(self, token, transport=None, interval=1.0):
        super().__init__(token, "https://api.iucnredlist.org/api/v4", transport, interval)

    def lookup(self, scientific_name):
        canonical = species_name(scientific_name)
        genus, species = canonical.split()
        version = self.get("/information/red_list_version")
        release = (version or {}).get("red_list_version")
        if not isinstance(release, str) or not re.fullmatch(r"\d{4}-[1-9][0-9]?", release):
            raise ReferenceUpstreamError("Red List release unavailable; cannot cite this result")
        payload = self.get("/taxa/scientific_name", {"genus_name": genus, "species_name": species})
        results = []
        mismatch = False
        if payload is not None:
            assessments = payload.get("assessments")
            if not isinstance(assessments, list):
                raise ReferenceUpstreamError("Malformed Red List assessment response")
            try:
                for item in assessments:
                    if not isinstance(item, dict) or not isinstance(item.get("latest"), bool):
                        raise ValueError("Missing latest flag")
                    if not item["latest"]:
                        continue
                    scopes = item.get("scopes")
                    if not isinstance(scopes, list) or not all(isinstance(s, dict) for s in scopes):
                        raise ValueError("Missing assessment scopes")
                    if not any(str(s.get("code")) == "1" for s in scopes):
                        continue
                    # Do not silently assign a regional or synonymous result to the requested species.
                    if species_name(item["taxon_scientific_name"]) != canonical:
                        mismatch = True
                        continue
                    fields = normalize_assessment({"scientific_name": canonical, "assessment_id": item["assessment_id"],
                        "category_code": item["red_list_category_code"], "scope_code": "1", "latest": True,
                        "year_published": item.get("year_published")})
                    record = dict(zip(("assessment_id","scientific_name","category_code","scope_code",
                                       "latest","year_published"), fields))
                    if record not in results:
                        results.append(record)
            except (ValueError, TypeError, AttributeError, KeyError) as exc:
                raise ReferenceUpstreamError("Malformed Red List assessment fields") from exc
        status = "matched" if len(results) == 1 else "ambiguous" if results else "name_mismatch" if mismatch else "not_found"
        return {"provider": "iucn", "release": release,
                "citation": f"IUCN. The IUCN Red List of Threatened Species. Version {release}.",
                "source_url": IUCN_SOURCE, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "match_status": status, "scientific_name": canonical,
                "assessment": results[0] if len(results) == 1 else None, "stored": False,
                "interpretation": "Latest global assessment only; no category inferred for a missing or ambiguous match."}


class ProtectedPlanetClient(ReferenceClient):
    def __init__(self, token, transport=None, interval=1.0):
        super().__init__(token, "https://api.protectedplanet.net/v4", transport, interval)

    def lookup(self, site_id):
        identifier = numeric_id(site_id)
        payload = self.get("/protected_areas/" + identifier, {"with_geometry": "false"})
        result = {"provider": "protected-planet", "source_url": PP_SOURCE,
                  "citation": "UNEP-WCMC and IUCN, Protected Planet: WDPCA (live API v4).",
                  "release": None, "retrieved_at": datetime.now(timezone.utc).isoformat(), "stored": False}
        if payload is None:
            return {**result, "match_status": "not_found", "site": None}
        try:
            item = payload["protected_area"]
            if numeric_id(item["site_id"]) != identifier:
                raise ValueError("Mismatching site ID")
            site_type = str(item["site_type"]).upper()
            if site_type not in {"PA", "OECM"}:
                raise ValueError("Unknown site type")
            countries = sorted({country_code(c["iso_3"]) for c in item["countries"]})
            name = optional_text(item.get("name_english") or item.get("name"), 400)
            if not countries or not name:
                raise ValueError("Missing name or country")
            site = {"site_id": identifier, "site_name": name, "site_type": site_type,
                    "countries": countries,
                    "management_category": optional_text((item.get("iucn_category") or {}).get("name")),
                    "status": optional_text((item.get("legal_status") or {}).get("name"))}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ReferenceUpstreamError("Malformed or restricted Protected Planet response") from exc
        return {**result, "match_status": "matched", "site": site,
                "interpretation": "Single-site metadata; no geometry, coverage calculation or parcel completeness claim. "
                                  "Monthly release not established by this response."}
