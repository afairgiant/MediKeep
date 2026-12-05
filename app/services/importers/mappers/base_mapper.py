"""
Base class for FHIR resource mappers.
Each mapper turns one FHIR resource type into column values for one MediKeep model.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple, Union

# What a mapper may raise on malformed input; the service skips the resource
MAPPING_ERRORS = (
    AttributeError,
    KeyError,
    IndexError,
    ValueError,
    TypeError,
    ArithmeticError,
)


@dataclass
class MappedRecord:
    """Column values for one row, plus what identifies it across imports."""

    record_type: str
    external_id: Optional[str]
    data: dict
    hash_parts: Tuple[Any, ...]  # Fields that define "the same record"
    label: str  # Short description for messages
    warnings: List[str] = field(default_factory=list)  # Values changed to fit
    # Source codes with no column (an RxNorm code, say), for relating records in one file
    source_codes: Dict[str, str] = field(default_factory=dict)
    # Set by mappers with `distinct_by_id`: the resource carries a business identifier
    # of its own
    has_identifier: bool = False


@dataclass(frozen=True)
class Skipped:
    """A resource that map() left out, with the warning to show for it."""

    reason: str


class BaseResourceMapper(ABC):
    """Base class for FHIR resource mappers."""

    RESOURCE_TYPE = "Resource"
    RECORD_TYPE = "record"  # Value of import_provenance.record_type
    MODEL: Any = None  # SQLAlchemy model the rows are written to
    # Pydantic create schema the mapped data must satisfy; with one set, the service
    # re-takes hash_parts from the validated data through hash_parts_for_data
    CREATE_SCHEMA: Any = None

    # Reference field of the resource that names its patient
    PATIENT_REFERENCE_FIELD = "subject"
    # Types of other bundle resources that map() reads through a reference
    REFERENCED_TYPES: Tuple[str, ...] = ()

    # Fields the user owns once a row exists; never overwritten on re-import
    preserve_on_update: Tuple[str, ...] = ("notes", "tags")
    # Columns a re-import leaves as stored when the file has no value for them (None);
    # kept_columns can narrow them per row. Edit detection also ignores a stored value
    # in them when the last file written to the row gave none; otherwise a change to it
    # counts as an edit. The columns are masked together, so list one column (as
    # EncounterMapper does) or columns the file always gives or omits together.
    preserve_when_missing: Tuple[str, ...] = ()
    # Two records from the same source whose ids differ are different records, even
    # when their content hash is equal (see the service for the exceptions)
    distinct_by_id: bool = False

    @abstractmethod
    def map(self, resource: dict, bundle: dict) -> Union[MappedRecord, Skipped, None]:
        """Map one resource to a MappedRecord; Skipped to skip it with a warning, None silently."""

    @abstractmethod
    def hash_parts_for_row(self, row: Any) -> Tuple[Any, ...]:
        """The same hash_parts, read back from an existing row."""

    def bundle_references(self, resource: dict) -> List[Tuple[str, dict]]:
        """(type in REFERENCED_TYPES, Reference) for each reference map() looks up in the bundle."""
        return []

    def hash_parts_for_data(self, data: dict) -> Tuple[Any, ...]:
        """hash_parts for mapped column values, read from an unsaved row like a stored one."""
        row = self.MODEL(**data) if self.MODEL is not None else SimpleNamespace(**data)
        return self.hash_parts_for_row(row)

    def kept_columns(self, data: dict, row: Any) -> Tuple[str, ...]:
        """Columns an update leaves as stored: the file has no value for them and the row has one."""
        return tuple(
            name
            for name in self.preserve_when_missing
            if data.get(name) is None and getattr(row, name, None) is not None
        )

    def covered(
        self, mapped: List[Tuple[MappedRecord, "BaseResourceMapper"]]
    ) -> List[MappedRecord]:
        """Records of this mapper that another record from the same file stands for.

        Called once per mapper after every resource has been mapped and validated, so
        the answer never depends on resources that were skipped. Those records are
        dropped from the plan without a warning.
        """
        return []
