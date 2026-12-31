import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    live_enabled: bool = False
    operator_token: str = field(default="", repr=False)
    gbif_username: str = ""
    gbif_password: str = field(default="", repr=False)
    max_archive_bytes: int = 200 * 1024 * 1024
    max_uncompressed_bytes: int = 1024 * 1024 * 1024

    climate_live_enabled: bool = False
    reference_access_enabled: bool = False
    reference_live_enabled: bool = False
    iucn_token: str = field(default="", repr=False)
    protected_planet_token: str = field(default="", repr=False)

    gemini_live_enabled: bool = False
    gemini_key: str = field(default="", repr=False)
    gemini_model: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(os.getenv("GAIANET_DATA_DIR", "data")),
            live_enabled=os.getenv("GAIANET_ENABLE_LIVE_INGEST", "").lower() == "true",
            operator_token=os.getenv("GAIANET_OPERATOR_TOKEN", ""),
            gbif_username=os.getenv("GBIF_USERNAME", ""),
            gbif_password=os.getenv("GBIF_PASSWORD", ""),
            gemini_live_enabled=os.getenv("GAIANET_ENABLE_GEMINI_LIVE", "").lower() == "true",
            gemini_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_model=os.getenv("GAIANET_GEMINI_MODEL", "").strip(),
            climate_live_enabled=os.getenv("GAIANET_ENABLE_CLIMATE_LIVE", "").lower() == "true",
            reference_access_enabled=os.getenv("GAIANET_ENABLE_REFERENCE_ACCESS", "").lower() == "true",
            reference_live_enabled=os.getenv("GAIANET_ENABLE_REFERENCE_LIVE_LOOKUP", "").lower() == "true",
            iucn_token=os.getenv("IUCN_API_TOKEN", ""),
            protected_planet_token=os.getenv("PROTECTED_PLANET_API_TOKEN", ""),
            max_archive_bytes=int(os.getenv("GAIANET_MAX_ARCHIVE_BYTES", 200 * 1024 * 1024)),
            max_uncompressed_bytes=int(os.getenv("GAIANET_MAX_UNCOMPRESSED_BYTES", 1024 * 1024 * 1024)),
        )
