"""GBIF Darwin Core Archive client, derived from GaiaNet's original ingestion design."""
import hashlib
import re
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from . import __version__
from .models import GBIFQuery

API = "https://api.gbif.org/v1/occurrence/download"
BASIS = ("HUMAN_OBSERVATION", "MACHINE_OBSERVATION", "PRESERVED_SPECIMEN")
# GBIF's public API redirects completed occurrence archives to its dedicated
# download host. Keep the allowlist exact (never accept arbitrary subdomains).
ALLOWED_DOWNLOAD_HOSTS = {
    "api.gbif.org", "download.gbif.org", "www.gbif.org", "occurrence-download.gbif.org",
}
KEY_PATTERN = re.compile(r"^[0-9]+-[0-9]+$")


class GBIFError(Exception):
    """An upstream or archive failure. Messages never include credentials or response bodies."""


def define_gbif_query_predicate(query: GBIFQuery) -> dict:
    # The v1 logic used 'within' for a date; that predicate instead accepts WKT geometry.
    # Keep the date, location, and basis-of-record filters as explicit predicates.
    return {
        "sendNotification": False,
        "format": "DWCA",
        "predicate": {
            "type": "and",
            "predicates": [
                {"type": "equals", "key": "COUNTRY", "value": query.country},
                {"type": "greaterThanOrEquals", "key": "EVENT_DATE", "value": query.start_date.isoformat()},
                {"type": "lessThanOrEquals", "key": "EVENT_DATE", "value": query.end_date.isoformat()},
                {"type": "equals", "key": "HAS_COORDINATE", "value": "true"},
                {"type": "equals", "key": "HAS_GEOSPATIAL_ISSUE", "value": "false"},
                {"type": "in", "key": "BASIS_OF_RECORD", "values": list(BASIS)},
            ],
        },
    }


def validate_key(key: str) -> str:
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise GBIFError("GBIF returned an invalid download key")
    return key


def check_download_url(url: str) -> None:
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise GBIFError("GBIF download URL is not on an approved HTTPS host")


class GBIFClient:
    def __init__(self, username: str = "", password: str = "", transport=None):
        self.username = username
        self.password = password
        self.transport = transport
        self._http = None

    @property
    def http(self) -> httpx.Client:
        # Preview/read-only mode starts without opening a network client.
        if self._http is None:
            self._http = httpx.Client(
                timeout=httpx.Timeout(45.0, connect=10.0),
                follow_redirects=False,
                transport=self.transport,
                headers={"User-Agent": f"GaiaNet/{__version__} (biodiversity research)"},
            )
        return self._http

    def close(self) -> None:
        if self._http is not None:
            self._http.close()

    def submit(self, query: GBIFQuery) -> str:
        if not self.username or not self.password:
            raise GBIFError("GBIF credentials are not configured")
        body = define_gbif_query_predicate(query)
        try:
            response = self.http.post(
                API + "/request", json=body, auth=(self.username, self.password)
            )
            if not response.is_success:
                raise GBIFError(f"GBIF rejected the download request (HTTP {response.status_code})")
            return validate_key(response.text.strip())
        except httpx.HTTPError as exc:
            # Do not retry POST automatically: it may have been accepted upstream.
            raise GBIFError("GBIF submission outcome is unknown; reconcile before retrying") from exc

    def status(self, key: str) -> dict:
        try:
            response = self.http.get(f"{API}/{validate_key(key)}")
            response.raise_for_status()
            metadata = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GBIFError("Unable to retrieve GBIF download metadata") from exc
        if not isinstance(metadata, dict) or not isinstance(metadata.get("status"), str):
            raise GBIFError("GBIF returned malformed download metadata")
        if metadata.get("key") and metadata["key"] != key:
            raise GBIFError("GBIF returned metadata for a different download")
        return metadata

    def download(self, url: str, destination: Path, max_bytes: int) -> str:
        """Download only from trusted GBIF hosts, with bounded size and atomic rename."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            for _ in range(5):
                check_download_url(url)
                with self.http.stream("GET", url) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise GBIFError("GBIF redirect missing location")
                        url = urljoin(url, location)
                        continue
                    response.raise_for_status()
                    if int(response.headers.get("content-length", "0")) > max_bytes:
                        raise GBIFError("GBIF archive exceeds configured size limit")
                    size = 0
                    sha = hashlib.sha256()
                    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                        temp_path = Path(output.name)
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > max_bytes:
                                raise GBIFError("GBIF archive exceeds configured size limit")
                            sha.update(chunk)
                            output.write(chunk)
                    temp_path.replace(destination)
                    return sha.hexdigest()
            raise GBIFError("Too many GBIF download redirects")
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise GBIFError("Unable to download GBIF archive") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
