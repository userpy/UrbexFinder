from datetime import date, datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, AwareDatetime, model_validator
from domain.renovation import RenovationStatus, normalize_address


class Observation(BaseModel):
    """A source observation; colour estimates must be explicitly labelled."""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source: str = Field(min_length=1, max_length=80)
    source_id: str = Field(min_length=1, max_length=150)
    address: str = Field(min_length=5, max_length=500)
    latitude: float | None = Field(default=None, ge=54.9, le=56.5, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=36.7, le=38.3, allow_inf_nan=False)
    district: str = Field(min_length=1, max_length=100)
    area: str = Field(min_length=1, max_length=150)
    status: RenovationStatus
    status_is_inferred: bool = False
    planned_period: str | None = Field(default=None, max_length=150)
    completed_at: date | None = None
    demolished: bool
    source_url: HttpUrl
    original_url: HttpUrl
    coordinates_source_url: HttpUrl | None = None
    evidence: str = Field(min_length=5, max_length=2000)
    source_verified_at: AwareDatetime
    correction: bool = False

    @model_validator(mode='after')
    def consistent(self):
        if self.status_is_inferred and (self.demolished or self.completed_at):
            raise ValueError('Inferred statuses cannot confirm demolition or completion dates')
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError('Both coordinates must be supplied together')
        if self.latitude is not None and self.coordinates_source_url is None:
            raise ValueError('Coordinates require a source URL')
        if self.demolished and self.status != RenovationStatus.completed:
            raise ValueError('Demolished buildings must have completed resettlement')
        if self.completed_at and self.completed_at > self.source_verified_at.date():
            raise ValueError('Completion cannot be later than source verification')
        if self.completed_at and self.status != RenovationStatus.completed:
            raise ValueError('Completion date requires an explicitly completed status')
        now = datetime.now(timezone.utc)
        if self.source_verified_at > now or (self.completed_at and self.completed_at > now.date()):
            raise ValueError('Future verification or completion date')
        if not normalize_address(self.address):
            raise ValueError('Empty normalized address')
        return self
