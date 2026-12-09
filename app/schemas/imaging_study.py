"""Schemas for Imaging Studies."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator

from app.schemas.base_tags import TaggedEntityResponseMixin, TaggedEntityUpdateMixin
from app.schemas.validators import (
    validate_link_ids,
    validate_link_note,
    validate_positive_id,
    validate_text_field,
)

TITLE_MAX_LENGTH = 255
NOTES_MAX_LENGTH = 5000
REPORT_MAX_LENGTH = 50000
MAX_ATTACHMENT_RUN_FILES = 50


class ImagingStudyUpdate(TaggedEntityUpdateMixin):
    """User-editable fields; header-derived fields change only through import."""

    # Length is checked after trimming, in validate_title
    title: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=NOTES_MAX_LENGTH)
    report_text: Optional[str] = Field(None, max_length=REPORT_MAX_LENGTH)
    practitioner_id: Optional[int] = Field(None, gt=0)

    @field_validator("title")
    @classmethod
    def validate_title(cls, v):
        return validate_text_field(v, max_length=TITLE_MAX_LENGTH, field_name="Name")

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v):
        return validate_text_field(v, max_length=NOTES_MAX_LENGTH, field_name="Notes")

    @field_validator("report_text")
    @classmethod
    def validate_report_text(cls, v):
        return validate_text_field(
            v, max_length=REPORT_MAX_LENGTH, field_name="Report text"
        )


class ImagingStudyResponse(TaggedEntityResponseMixin):
    id: int
    patient_id: int
    study_instance_uid: str
    study_date: Optional[date] = None
    modalities: Optional[List[str]] = []
    body_part: Optional[str] = None
    study_description: Optional[str] = None
    accession_number: Optional[str] = None
    institution_name: Optional[str] = None
    referring_physician: Optional[str] = None
    title: Optional[str] = None
    notes: Optional[str] = None
    report_text: Optional[str] = None
    practitioner_id: Optional[int] = None
    series_count: int
    instance_count: int
    total_size: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ImagingStudyLinkCreate(BaseModel):
    """Link one record to an imaging study (study side)."""

    entity_id: int
    relevance_note: Optional[str] = None

    @field_validator("entity_id")
    @classmethod
    def validate_entity_id(cls, v):
        return validate_positive_id(v, field_name="Record ID", required=True)

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return validate_link_note(v)


class ImagingStudyLinkBulkCreate(BaseModel):
    """Link several records to an imaging study (study side)."""

    entity_ids: List[int]
    relevance_note: Optional[str] = None

    @field_validator("entity_ids")
    @classmethod
    def validate_entity_ids(cls, v):
        return validate_link_ids(v, "record")

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return validate_link_note(v)


class RecordImagingStudyLinkCreate(BaseModel):
    """Link one imaging study to a record (record side)."""

    imaging_study_id: int
    relevance_note: Optional[str] = None

    @field_validator("imaging_study_id")
    @classmethod
    def validate_imaging_study_id(cls, v):
        return validate_positive_id(v, field_name="Imaging study ID", required=True)

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return validate_link_note(v)


class RecordImagingStudyLinkBulkCreate(BaseModel):
    """Link several imaging studies to a record (record side)."""

    imaging_study_ids: List[int]
    relevance_note: Optional[str] = None

    @field_validator("imaging_study_ids")
    @classmethod
    def validate_imaging_study_ids(cls, v):
        return validate_link_ids(v, "imaging study")

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return validate_link_note(v)


class ImagingStudyLinkUpdate(BaseModel):
    """Update the note on a link. Only fields that are sent are changed."""

    relevance_note: Optional[str] = None

    @field_validator("relevance_note")
    @classmethod
    def validate_relevance_note(cls, v):
        return validate_link_note(v)


class ImagingStudyLinkResponse(BaseModel):
    """A link plus display fields for both the record and the imaging study."""

    id: int
    imaging_study_id: int
    entity_id: int
    relevance_note: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    entity_name: Optional[str] = None
    entity_date: Optional[date] = None
    entity_status: Optional[str] = None
    imaging_study_name: Optional[str] = None
    imaging_study_date: Optional[date] = None

    model_config = ConfigDict(from_attributes=True)


class ImagingInstanceResponse(BaseModel):
    """Per-image fields the viewer needs; the file path stays server-side."""

    id: int
    sop_instance_uid: str
    instance_number: Optional[int] = None
    rows: Optional[int] = None
    cols: Optional[int] = None
    number_of_frames: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class ImagingSeriesResponse(BaseModel):
    id: int
    series_instance_uid: str
    modality: Optional[str] = None
    series_number: Optional[int] = None
    series_description: Optional[str] = None
    instance_count: int
    instances: List[ImagingInstanceResponse] = []

    model_config = ConfigDict(from_attributes=True)


class DicomTagResponse(BaseModel):
    """One header tag; binary values give only binary_length, sequences only items."""

    tag: str
    keyword: str
    name: str
    vr: str
    value: Optional[str] = None
    binary_length: Optional[int] = None
    items: Optional[List[List["DicomTagResponse"]]] = None


class ImagingInstanceTagsResponse(BaseModel):
    """truncated is set when tags or sequence items were left out to cap the size."""

    tags: List[DicomTagResponse]
    truncated: bool


class ImagingStudyMove(BaseModel):
    target_patient_id: int = Field(..., gt=0)


class ImagingImportSkippedFile(BaseModel):
    """A file left out of an import; reason is a stable code (see SkipReason)."""

    name: str
    reason: str

    model_config = ConfigDict(from_attributes=True)


class ImagingImportStudyResult(BaseModel):
    study_id: int
    created: bool
    series_added: int
    instances_added: int
    patient_mismatch: bool

    model_config = ConfigDict(from_attributes=True)


class ImagingImportSummary(BaseModel):
    """skipped is capped; skipped_count counts every skipped file.

    failed_count counts the skips that may have been images, leaving out ignored
    entries and files that are not DICOM.
    """

    studies: List[ImagingImportStudyResult]
    instances_added: int
    duplicates_skipped: int
    skipped: List[ImagingImportSkippedFile]
    skipped_count: int
    failed_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class ImagingImportJobResponse(BaseModel):
    job_id: str
    status: str
    patient_id: int
    total_files: int
    processed_files: int
    summary: Optional[ImagingImportSummary] = None
    error: Optional[str] = None


class ImagingAttachmentCandidate(BaseModel):
    """An attachment that looks like a DICOM file or an imaging archive."""

    file_id: int
    file_name: str
    file_size: Optional[int] = None
    uploaded_at: datetime
    entity_type: str
    # The export scope of the record's type, such as "procedures"
    record_type: str
    record_id: int
    record_name: str
    record_date: Optional[date] = None
    imported: bool

    model_config = ConfigDict(from_attributes=True)


class ImagingAttachmentRunCreate(BaseModel):
    """Attachments to import together, counted once against the import limit."""

    file_ids: List[PositiveInt] = Field(
        ..., min_length=1, max_length=MAX_ATTACHMENT_RUN_FILES
    )

    @field_validator("file_ids")
    @classmethod
    def validate_file_ids(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("File IDs must not repeat")
        return v


class ImagingAttachmentRunResponse(BaseModel):
    run_id: str
