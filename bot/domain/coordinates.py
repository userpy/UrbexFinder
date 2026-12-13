from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .decimal6 import d6
from .errors import InvalidCoordinates


@dataclass(frozen=True)
class Coordinates:
    latitude: Decimal
    longitude: Decimal

    def __post_init__(self):
        for field, limit in (("latitude", 90), ("longitude", 180)):
            try:
                value = Decimal(str(getattr(self, field)))
                if not value.is_finite() or not -limit <= value <= limit:
                    raise InvalidCoordinates(f"Invalid {field}")
                object.__setattr__(self, field, d6(value))
            except (InvalidOperation, TypeError, ValueError) as error:
                raise InvalidCoordinates(f"Invalid {field}") from error
