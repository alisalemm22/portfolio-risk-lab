"""Shared request constraints and the versioned analysis response."""

from dataclasses import dataclass, field
from datetime import date
import math
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator


MAX_OBSERVATIONS = 1000
MAX_SERIES = 24
MAX_CALENDAR_SESSIONS = 2000
WEIGHT_TOLERANCE = 1e-9
MAX_CAPITAL = 1e12


def _iso_date(value):
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("Use an ISO date in YYYY-MM-DD format.")
    return value


def _ordered_dates(values):
    if any(left >= right for left, right in zip(values, values[1:])):
        raise ValueError("Session dates must be unique and sorted ascending.")
    return values


def _weights(values):
    if not math.isclose(math.fsum(values.values()), 1, rel_tol=0, abs_tol=WEIGHT_TOLERANCE):
        raise ValueError("Portfolio weights must sum to 1.")
    return values


SessionDate = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
                        AfterValidator(_iso_date)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9^][A-Za-z0-9._:=^-]{0,63}$")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]
PositiveCapital = Annotated[FiniteNumber, Field(gt=0, le=MAX_CAPITAL)]
Weight = Annotated[FiniteNumber, Field(ge=0, le=1)]
Weights = Annotated[dict[Identifier, Weight], Field(min_length=1, max_length=MAX_SERIES),
                    AfterValidator(_weights)]
Calendar = Annotated[list[SessionDate], Field(min_length=1, max_length=MAX_CALENDAR_SESSIONS),
                     AfterValidator(_ordered_dates)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class DataProvenance(StrictModel):
    kind: Literal["synthetic", "historical_market", "user_provided", "unverified"] = "user_provided"
    source: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    details: Annotated[str, StringConstraints(min_length=1, max_length=1000)] | None = None


class AnalysisRequest(StrictModel):
    currency: Currency = "USD"
    provenance: DataProvenance | None = None


class TimeSeriesRequest(AnalysisRequest):
    session_calendar: Calendar | None = None


class DailyTable(StrictModel):
    dates: Annotated[list[SessionDate], Field(min_length=1, max_length=MAX_OBSERVATIONS),
                     AfterValidator(_ordered_dates)]
    columns: Annotated[
        dict[Identifier, Annotated[list[FiniteNumber | None], Field(max_length=MAX_OBSERVATIONS)]],
        Field(min_length=1, max_length=MAX_SERIES),
    ]

    @model_validator(mode="after")
    def matching_series_lengths(self):
        if any(len(values) != len(self.dates) for values in self.columns.values()):
            raise ValueError("Each column must have exactly one value per date.")
        return self


@dataclass
class Analysis:
    results: dict
    assumptions: dict
    coverage: dict
    warnings: list[str] = field(default_factory=list)
    sources: tuple[str, ...] = ()


class AnalysisResponse(StrictModel):
    results: dict[str, Any]
    assumptions: dict[str, Any]
    coverage: dict[str, Any]
    warnings: list[str]
    experiment: dict[str, Any]
    reproducibility: dict[str, Any]
    application_version: str


class ErrorDetail(StrictModel):
    field: str
    type: str


class PublicError(StrictModel):
    code: str
    message: str
    details: list[ErrorDetail]


class ErrorResponse(StrictModel):
    error: PublicError
