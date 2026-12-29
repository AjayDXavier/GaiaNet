"""Validated internal reference-data contracts. Protected-area categories are not Red List status."""
from typing import Literal
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RED_LIST_CATEGORIES = frozenset({"EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD", "NE"})


def species_name(value: str) -> str:
    parts = value.split()
    if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z][A-Za-z-]{0,79}", word) for word in parts):
        raise ValueError("Use a canonical scientific binomial (genus and species, without author)")
    return f"{parts[0].capitalize()} {parts[1].lower()}"


def country_code(value: str) -> str:
    value = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError("Use a three-letter country code")
    return value


class SpeciesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scientific_name: str = Field(max_length=160)

    @field_validator("scientific_name")
    @classmethod
    def canonical_name(cls, value):
        return species_name(value)


class SiteQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_id: int = Field(gt=0, le=2**63 - 1)


class ReferenceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["iucn", "protected-planet"]
    release: str = Field(max_length=25)
    citation: str = Field(min_length=8, max_length=1000)
    permission_reference: str = Field(min_length=3, max_length=300, repr=False)
    legacy_site_type: Literal["PA", "OECM"] | None = None

    @model_validator(mode="after")
    def release_format(self):
        # IUCN version and Protected Planet monthly release are separate formats.
        pattern = r"\d{4}-[1-9][0-9]?" if self.provider == "iucn" else r"\d{4}-(?:0[1-9]|1[0-2])"
        if not re.fullmatch(pattern, self.release):
            raise ValueError("Use the provider's release identifier: YYYY-N for IUCN, YYYY-MM for Protected Planet")
        if self.provider == "iucn" and self.legacy_site_type:
            raise ValueError("Legacy site type applies only to Protected Planet")
        return self

    @field_validator("citation", "permission_reference")
    @classmethod
    def trimmed(cls, value):
        if not value.strip():
            raise ValueError("Cannot be blank")
        return value.strip()
