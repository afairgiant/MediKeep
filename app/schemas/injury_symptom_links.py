"""An injury's or symptom's link as listed from the other record's side."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class RecordInjuryLink(BaseModel):
    """A link to an injury, listed on a condition, medication, procedure or treatment."""

    id: int
    injury_id: int
    relevance_note: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    injury: dict


class RecordSymptomLink(BaseModel):
    """A link to a symptom, listed on a condition, medication or treatment."""

    id: int
    symptom_id: int
    relevance_note: Optional[str] = None
    # Only medication links have one
    relationship_type: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    symptom: dict
