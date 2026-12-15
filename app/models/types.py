"""Column types shared by the models."""

from datetime import datetime, timezone

from sqlalchemy import DateTime
from sqlalchemy.types import TypeDecorator


class UtcDateTime(TypeDecorator):
    """A date-time column without a zone that holds UTC wall time.

    Values read back are aware (UTC), so every API response carries a zone.
    Aware values being written or compared are converted to UTC first; naive
    ones are taken to be UTC already.

    Use this for every date-time column. A plain ``DateTime`` returns naive
    values, which a browser reads as its own local time.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        # A plain date can be bound too, as a range bound
        if isinstance(value, datetime) and value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)

    def coerce_compared_value(self, op, value):
        # A timedelta or a plain date keeps the type it would have against DateTime
        if isinstance(value, datetime):
            return self
        return self.impl_instance.coerce_compared_value(op, value)
