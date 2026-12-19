"""
Maps FHIR Encounter resources onto the Encounter table.

A concept's name is its coding display, else its text. The resource's own
narrative, participants and locations are never read, and no clinician or place
is created.
"""

import re
from datetime import date, datetime, time
from typing import Any, List, Optional, Tuple, Union

from app.core.utils.datetime_utils import get_facility_timezone, get_facility_today
from app.models.clinical import Encounter
from app.schemas.encounter import EncounterCreate

from . import _fhir as f
from .base_mapper import BaseResourceMapper, MappedRecord, Skipped

# Statuses that are kept on any date; "planned" is kept from the facility's today on
# (see PLANNED); any other status leaves the record out
KEPT_STATUSES = ("finished", "arrived", "triaged", "in-progress", "onleave")
PLANNED = "planned"

LEFT_OUT = (
    "Encounters: visits without a full, valid date, planned visits dated before today, "
    "and visits that are cancelled, entered in error or of unknown status were left out"
)
NO_REASON = "no visit reason or type in the file, 'Visit' is used"
DEFAULT_REASON = "Visit"

MIN_NAME = 2
MAX_REASON = 200
MAX_TYPE = 100
MAX_NOTES = 5000
MIN_MINUTES = 1
MAX_MINUTES = 600

# A full date at the start of the text. date.fromisoformat alone would also accept
# "20240301" and "2024-W09-5"
FULL_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}", re.ASCII)

# Columns a re-import overwrites, except visit_time and duration_minutes when the file
# gives no storable value for them (a file without a time that moves the visit still
# clears visit_time; a stored duration is kept). A local edit to any of them marks
# the row as edited, except a stored visit_time or duration_minutes when the last
# file written to the row gave no storable value for it.
# notes is written only on create and is not hashed, so visits that differ only in notes
# are one row; two with ids from the same source whose ids differ are never matched to
# each other (see distinct_by_id)
HASH_FIELDS = ("date", "visit_time", "reason", "visit_type", "duration_minutes")


def _label(concept: Any) -> Optional[str]:
    """The name of a concept: its coding display, else its text.

    The display is the first whose stripped value has 2+ characters. The text is
    used, stripped, only when it is a string of 2+ characters once stripped.
    """
    for coding in f.codings(concept):
        display = coding.get("display")
        if isinstance(display, str) and len(display.strip()) >= MIN_NAME:
            return display.strip()
    text = f.obj(concept).get("text")
    if isinstance(text, str) and len(text.strip()) >= MIN_NAME:
        return text.strip()
    return None


def _labels(concepts: Any) -> List[str]:
    """The name of each object in a list of concepts that has one, in file order."""
    return [d for d in (_label(c) for c in f.objects(concepts)) if d]


def _parse_instant(value: Any) -> Optional[Tuple[date, Optional[datetime]]]:
    """(day, moment) of a FHIR instant; None when it has no full valid day.

    The moment is None unless the text is a full date-time whose day is the one
    written first.
    """
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not FULL_DATE.match(value):
        return None
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return None
    moment = None
    if value[10:11] == "T":
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            parsed = None
        # Python 3.14 reads T24:00:00 as midnight of the next day; that is not this visit
        if parsed is not None and parsed.date() == day:
            moment = parsed
    return day, moment


def _has_offset(moment: Optional[datetime]) -> bool:
    """True when the moment carries a UTC offset, zero included."""
    return moment is not None and moment.utcoffset() is not None


def _local_start(day: date, moment: Optional[datetime]) -> Tuple[date, Optional[time]]:
    """The facility's date and HH:MM for a start with an offset; the written date and no time otherwise."""
    if not _has_offset(moment):
        return day, None
    try:
        local = moment.astimezone(get_facility_timezone())
    except OverflowError:  # the instant falls outside datetime's years
        return day, None
    return local.date(), time(local.hour, local.minute)


def _minutes(start: Optional[datetime], end: Optional[datetime]) -> Optional[int]:
    """Whole minutes from start to end, 1 to 600; None when either has no offset or it is out of range."""
    if not (_has_offset(start) and _has_offset(end)):
        return None
    minutes = int((end - start).total_seconds() // 60)
    return minutes if MIN_MINUTES <= minutes <= MAX_MINUTES else None


class EncounterMapper(BaseResourceMapper):
    """Encounter -> encounters row."""

    RESOURCE_TYPE = "Encounter"
    RECORD_TYPE = "encounter"
    MODEL = Encounter
    CREATE_SCHEMA = EncounterCreate
    PATIENT_REFERENCE_FIELD = "subject"
    # With no storable start time or duration in the file an update leaves the stored
    # one as it is, except that a file without a time that moves the visit to another
    # date clears the time (see kept_columns); a stored value is no local edit when
    # the last file written to the row gave no storable value for it
    preserve_when_missing = ("visit_time", "duration_minutes")
    distinct_by_id = True

    def kept_columns(self, data: dict, row: Any) -> Tuple[str, ...]:
        """The base columns, except that a stored start time is kept only on the file's date:
        a file without a time that moves the visit clears it.
        """
        kept = super().kept_columns(data, row)
        if data.get("date") != row.date:
            return tuple(name for name in kept if name != "visit_time")
        return kept

    def map(self, resource: dict, bundle: dict) -> Union[MappedRecord, Skipped, None]:
        """Map one Encounter; Skipped, with one fixed sentence, for a visit that is not kept."""
        status = resource.get("status")
        if not isinstance(status, str):
            return Skipped(LEFT_OUT)
        status = status.strip().lower()
        if status not in KEPT_STATUSES and status != PLANNED:
            return Skipped(LEFT_OUT)
        period = f.obj(resource.get("period"))
        start = _parse_instant(period.get("start"))
        if start is None:
            return Skipped(LEFT_OUT)
        written_day, start_moment = start
        day, visit_time = _local_start(written_day, start_moment)
        # A planned visit whose day has passed may never have taken place; "today" is
        # the facility's date, compared with the converted date
        if status == PLANNED and day < get_facility_today():
            return Skipped(LEFT_OUT)
        end = _parse_instant(period.get("end"))

        warnings: List[str] = []
        types = _labels(resource.get("type"))
        reasons = _labels(resource.get("reasonCode"))
        reason = (reasons or types or [None])[0]
        if reason is None:
            warnings.append(NO_REASON)
            reason = DEFAULT_REASON
        data = {
            "date": day,
            "visit_time": visit_time,
            "reason": f.fit(reason, MAX_REASON, warnings, "visit reason"),
            "visit_type": f.fit(
                types[0] if types else None, MAX_TYPE, warnings, "visit type"
            ),
            "duration_minutes": _minutes(start_moment, end[1] if end else None),
            "notes": f.fit(
                self._notes(resource, reasons), MAX_NOTES, warnings, "notes"
            ),
        }
        return MappedRecord(
            record_type=self.RECORD_TYPE,
            external_id=f.resource_id(resource),
            data=data,
            hash_parts=self.hash_parts_for_data(data),
            label=f"Encounter/{f.resource_id(resource) or '?'}",
            warnings=warnings,
            has_identifier=any(
                f.text(item.get("value")) for item in f.objects(resource.get("identifier"))
            ),
        )

    def hash_parts_for_row(self, row: Any) -> Tuple[Any, ...]:
        """The hashed columns; content_hash folds case, spacing and date format."""
        return tuple(getattr(row, name) for name in HASH_FIELDS)

    @staticmethod
    def _notes(resource: dict, reasons: List[str]) -> Optional[str]:
        """The Reasons and Discharge lines, each name on one line."""
        lines = []
        if reasons:
            seen = {f.fold(reasons[0])}
            others = []
            for name in reasons[1:]:
                if f.fold(name) not in seen:
                    seen.add(f.fold(name))
                    others.append(" ".join(name.split()))
            if others:
                lines.append(f"Reasons: {'; '.join(others)}")
        discharge = _label(
            f.obj(resource.get("hospitalization")).get("dischargeDisposition")
        )
        if discharge:
            lines.append(f"Discharge: {' '.join(discharge.split())}")
        return "\n".join(lines) or None
