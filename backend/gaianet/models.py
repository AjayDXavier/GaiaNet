from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class GBIFQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: str = Field(description="Two-letter GBIF country code", min_length=2, max_length=2)
    start_date: date = Field(default_factory=lambda: datetime.now(timezone.utc).date() - timedelta(days=6))
    end_date: date = Field(default_factory=lambda: datetime.now(timezone.utc).date())

    @field_validator("country")
    @classmethod
    def country_code(cls, country: str) -> str:
        country = country.upper()
        if not country.isascii() or not country.isalpha():
            raise ValueError("Provide a two-letter country code")
        return country

    @model_validator(mode="after")
    def bounded_dates(self):
        if self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        if self.end_date > datetime.now(timezone.utc).date():
            raise ValueError("end_date cannot be in the future")
        if (self.end_date - self.start_date).days > 366:
            raise ValueError("Please limit a job to approximately one year")
        return self
