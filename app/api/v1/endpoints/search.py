import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import exists, func, or_
from sqlalchemy.orm import Session

from app.api import deps
from app.core.database.utils import (
    contains_code_ignore_case,
    contains_ignore_case,
    json_array_elements,
)
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_data_access, log_endpoint_access
from app.models.models import (
    Allergy,
    BloodDonation,
    Condition,
    Encounter,
    ImagingStudy,
    Immunization,
    Injury,
    LabResult,
    MedicalEquipment,
    Medication,
    Procedure,
    Symptom,
    Treatment,
    Vitals,
)

logger = get_logger(__name__, "app")

router = APIRouter()

# Constants
DEFAULT_SEARCH_SCORE = 0.9

# Group key -> model for every searchable record type; each taggable model must be here
SEARCH_TYPE_MODELS = {
    "medications": Medication,
    "conditions": Condition,
    "lab_results": LabResult,
    "procedures": Procedure,
    "immunizations": Immunization,
    "treatments": Treatment,
    "encounters": Encounter,
    "allergies": Allergy,
    "injuries": Injury,
    "symptoms": Symptom,
    "medical_equipment": MedicalEquipment,
    "blood_donations": BloodDonation,
    "imaging_studies": ImagingStudy,
    "vitals": Vitals,
}

# Sort normalization: frontend values -> internal handling
SORT_ALIASES = {
    "relevance": "date_desc",
    "date": "date_desc",
}


def _tag_text_filter(db: Session, tags_column, query_lower: str):
    """EXISTS clause: any element of the JSON tags array contains the term, case-insensitive."""
    elements = json_array_elements(db, tags_column)
    return exists().where(contains_ignore_case(elements.c.value, query_lower))


def _apply_date_filter(query_obj, date_col, date_from, date_to):
    """Apply optional date range filters to a query."""
    if date_from:
        query_obj = query_obj.filter(date_col >= date_from)
    if date_to:
        # Include the entire end date (up to end of day)
        query_obj = query_obj.filter(date_col <= date_to)
    return query_obj


def _apply_sort(query_obj, sort: str, date_col, title_col=None, nulls_last=False):
    """Apply sorting to a query. Falls back to date desc for unknown sort values.

    Set nulls_last for nullable date columns so undated records sort after
    dated ones in both directions (PostgreSQL otherwise puts NULLs first on DESC).
    Records without a title always sort after titled ones.
    """
    date_asc = date_col.asc()
    date_desc = date_col.desc()
    if nulls_last:
        date_asc = date_asc.nulls_last()
        date_desc = date_desc.nulls_last()
    if sort == "date_asc":
        return query_obj.order_by(date_asc)
    if title_col is not None and sort in ("title", "title_desc"):
        order = title_col.asc() if sort == "title" else title_col.desc()
        return query_obj.order_by(order.nulls_last())
    # date_desc is the default (including for "relevance")
    return query_obj.order_by(date_desc)


def _windowed_query(query_obj, model_id_col, skip: int, limit: int):
    """Execute a query with window count to avoid separate COUNT query.

    Returns (items, count) where items are the model instances and count
    is the total matching rows.
    """
    windowed = query_obj.add_columns(
        func.count(model_id_col).over().label("_total_count")
    )
    rows = windowed.offset(skip).limit(limit).all()
    if not rows:
        return [], 0
    items = [row[0] for row in rows]
    count = rows[0][1]
    return items, count


def _parse_date(date_str: Optional[str]) -> Optional[datetime.date]:
    """Parse an ISO date string, returning None on invalid input."""
    if not date_str:
        return None
    try:
        return datetime.date.fromisoformat(date_str)
    except (ValueError, TypeError):
        return None


# Response models
class SearchItemBase(BaseModel):
    id: int
    type: str
    highlight: str
    score: float
    tags: List[str] = []


class MedicationSearchItem(SearchItemBase):
    medication_name: str
    dosage: Optional[str]
    status: Optional[str]
    start_date: Optional[str]


class ConditionSearchItem(SearchItemBase):
    condition_name: Optional[str]
    diagnosis: Optional[str]
    status: Optional[str]
    diagnosed_date: Optional[str]


class LabResultSearchItem(SearchItemBase):
    test_name: str
    result: Optional[str]
    status: Optional[str]
    test_date: Optional[str]


class ProcedureSearchItem(SearchItemBase):
    name: str
    description: Optional[str]
    status: Optional[str]
    procedure_date: Optional[str]


class ImmunizationSearchItem(SearchItemBase):
    vaccine_name: str
    dose_number: Optional[int]
    status: Optional[str]
    administered_date: Optional[str]


class TreatmentSearchItem(SearchItemBase):
    treatment_name: str
    treatment_type: Optional[str]
    description: Optional[str]
    status: Optional[str]
    start_date: Optional[str]


class EncounterSearchItem(SearchItemBase):
    visit_type: Optional[str]
    chief_complaint: Optional[str]
    reason: Optional[str]
    encounter_date: Optional[str]


class AllergySearchItem(SearchItemBase):
    allergen: str
    reaction: Optional[str]
    severity: Optional[str]
    identified_date: Optional[str]


class InjurySearchItem(SearchItemBase):
    injury_name: str
    body_part: Optional[str]
    severity: Optional[str]
    status: Optional[str]
    date_of_injury: Optional[str]


class SymptomSearchItem(SearchItemBase):
    symptom_name: str
    category: Optional[str]
    status: Optional[str]
    first_occurrence_date: Optional[str]


class MedicalEquipmentSearchItem(SearchItemBase):
    equipment_name: str
    equipment_type: Optional[str]
    manufacturer: Optional[str]
    status: Optional[str]
    prescribed_date: Optional[str]


class BloodDonationSearchItem(SearchItemBase):
    donation_type: str
    location: Optional[str]
    donation_date: Optional[str]


class ImagingStudySearchItem(SearchItemBase):
    title: Optional[str]
    study_description: Optional[str]
    modalities: List[str]
    body_part: Optional[str]
    study_date: Optional[str]


class VitalSearchItem(SearchItemBase):
    systolic_bp: Optional[int]
    diastolic_bp: Optional[int]
    heart_rate: Optional[int]
    temperature: Optional[float]
    weight: Optional[float]
    recorded_date: Optional[str]


class SearchResultGroup(BaseModel):
    count: int
    items: List[Any]


class PaginationInfo(BaseModel):
    skip: int
    limit: int
    has_more: bool


class SearchResponse(BaseModel):
    query: str
    total_count: int
    results: Dict[str, SearchResultGroup]
    pagination: PaginationInfo


@router.get("/", response_model=SearchResponse)
def search_patient_records(
    *,
    q: Optional[str] = Query(
        None, min_length=1, description="Search query (omit to list all records)"
    ),
    types: Optional[List[str]] = Query(None, description="Filter by record types"),
    skip: int = Query(0, ge=0, description="Pagination offset"),
    limit: int = Query(default=20, le=100, description="Results per type"),
    sort: str = Query(
        "relevance", description="Sort by: relevance, date_desc, date_asc, title"
    ),
    date_from: Optional[str] = Query(
        None, description="Filter records from this date (ISO format)"
    ),
    date_to: Optional[str] = Query(
        None, description="Filter records up to this date (ISO format)"
    ),
    request: Request,
    db: Session = Depends(deps.get_db),
    target_patient_id: int = Depends(deps.get_accessible_patient_id),
) -> Any:
    """
    Search across all medical record types for a specific patient.
    When q is omitted, returns all records (list mode).
    Consolidates multiple API calls into a single efficient search.
    """
    log_endpoint_access(
        logger,
        request,
        target_patient_id,
        "search_request_received",
        patient_id=target_patient_id,
        query=q,
        types=types,
        types_count=len(types) if types else 0,
        skip=skip,
        limit=limit,
    )

    query_lower = q.lower() if q else None

    # Normalize sort aliases from frontend
    sort = SORT_ALIASES.get(sort, sort)

    # Parse date filters
    parsed_date_from = _parse_date(date_from)
    parsed_date_to = _parse_date(date_to)

    results = {}
    total_count = 0

    search_types = types if types else list(SEARCH_TYPE_MODELS)

    # Search medications
    if "medications" in search_types:
        medications_query = db.query(Medication).filter(
            Medication.patient_id == target_patient_id
        )
        if query_lower:
            medications_query = medications_query.filter(
                or_(
                    contains_ignore_case(Medication.medication_name, query_lower),
                    contains_ignore_case(Medication.dosage, query_lower),
                    contains_ignore_case(Medication.indication, query_lower),
                    _tag_text_filter(db, Medication.tags, query_lower),
                )
            )

        medications_query = _apply_date_filter(
            medications_query,
            Medication.effective_period_start,
            parsed_date_from,
            parsed_date_to,
        )
        medications_query = _apply_sort(
            medications_query,
            sort,
            Medication.effective_period_start,
            title_col=Medication.medication_name,
        )

        medications, med_count = _windowed_query(
            medications_query, Medication.id, skip, limit
        )

        results["medications"] = SearchResultGroup(
            count=med_count,
            items=[
                MedicationSearchItem(
                    id=med.id,
                    type="medication",
                    medication_name=med.medication_name,
                    dosage=med.dosage,
                    status=med.status,
                    start_date=(
                        med.effective_period_start.isoformat()
                        if med.effective_period_start
                        else None
                    ),
                    tags=med.tags or [],
                    highlight=med.medication_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for med in medications
            ],
        )
        total_count += med_count

    # Search conditions
    if "conditions" in search_types:
        conditions_query = db.query(Condition).filter(
            Condition.patient_id == target_patient_id
        )
        if query_lower:
            conditions_query = conditions_query.filter(
                or_(
                    contains_ignore_case(Condition.condition_name, query_lower),
                    contains_ignore_case(Condition.diagnosis, query_lower),
                    contains_ignore_case(Condition.notes, query_lower),
                    _tag_text_filter(db, Condition.tags, query_lower),
                )
            )

        conditions_query = _apply_date_filter(
            conditions_query, Condition.onset_date, parsed_date_from, parsed_date_to
        )
        conditions_query = _apply_sort(
            conditions_query,
            sort,
            Condition.onset_date,
            title_col=Condition.condition_name,
        )

        conditions, cond_count = _windowed_query(
            conditions_query, Condition.id, skip, limit
        )

        results["conditions"] = SearchResultGroup(
            count=cond_count,
            items=[
                ConditionSearchItem(
                    id=cond.id,
                    type="condition",
                    condition_name=cond.condition_name,
                    diagnosis=cond.diagnosis,
                    status=cond.status,
                    diagnosed_date=(
                        cond.onset_date.isoformat() if cond.onset_date else None
                    ),
                    tags=cond.tags or [],
                    highlight=cond.condition_name or cond.diagnosis or "Condition",
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for cond in conditions
            ],
        )
        total_count += cond_count

    # Search lab results
    if "lab_results" in search_types:
        lab_results_query = db.query(LabResult).filter(
            LabResult.patient_id == target_patient_id
        )
        if query_lower:
            lab_results_query = lab_results_query.filter(
                or_(
                    contains_ignore_case(LabResult.test_name, query_lower),
                    contains_ignore_case(LabResult.labs_result, query_lower),
                    contains_ignore_case(LabResult.notes, query_lower),
                    _tag_text_filter(db, LabResult.tags, query_lower),
                )
            )

        lab_results_query = _apply_date_filter(
            lab_results_query,
            LabResult.completed_date,
            parsed_date_from,
            parsed_date_to,
        )
        lab_results_query = _apply_sort(
            lab_results_query,
            sort,
            LabResult.completed_date,
            title_col=LabResult.test_name,
        )

        lab_results, lab_count = _windowed_query(
            lab_results_query, LabResult.id, skip, limit
        )

        results["lab_results"] = SearchResultGroup(
            count=lab_count,
            items=[
                LabResultSearchItem(
                    id=lab.id,
                    type="lab_result",
                    test_name=lab.test_name,
                    result=lab.labs_result,
                    status=lab.status,
                    test_date=(
                        lab.completed_date.isoformat() if lab.completed_date else None
                    ),
                    tags=lab.tags or [],
                    highlight=lab.test_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for lab in lab_results
            ],
        )
        total_count += lab_count

    # Search procedures
    if "procedures" in search_types:
        procedures_query = db.query(Procedure).filter(
            Procedure.patient_id == target_patient_id
        )
        if query_lower:
            procedures_query = procedures_query.filter(
                or_(
                    contains_ignore_case(Procedure.procedure_name, query_lower),
                    contains_ignore_case(Procedure.description, query_lower),
                    contains_ignore_case(Procedure.notes, query_lower),
                    _tag_text_filter(db, Procedure.tags, query_lower),
                )
            )

        procedures_query = _apply_date_filter(
            procedures_query, Procedure.date, parsed_date_from, parsed_date_to
        )
        procedures_query = _apply_sort(
            procedures_query, sort, Procedure.date, title_col=Procedure.procedure_name
        )

        procedures, proc_count = _windowed_query(
            procedures_query, Procedure.id, skip, limit
        )

        results["procedures"] = SearchResultGroup(
            count=proc_count,
            items=[
                ProcedureSearchItem(
                    id=proc.id,
                    type="procedure",
                    name=proc.procedure_name,
                    description=proc.description,
                    status=proc.status,
                    procedure_date=proc.date.isoformat() if proc.date else None,
                    tags=proc.tags or [],
                    highlight=proc.procedure_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for proc in procedures
            ],
        )
        total_count += proc_count

    # Search immunizations
    if "immunizations" in search_types:
        immunizations_query = db.query(Immunization).filter(
            Immunization.patient_id == target_patient_id
        )
        if query_lower:
            immunizations_query = immunizations_query.filter(
                or_(
                    contains_ignore_case(Immunization.vaccine_name, query_lower),
                    contains_ignore_case(Immunization.notes, query_lower),
                    _tag_text_filter(db, Immunization.tags, query_lower),
                )
            )

        immunizations_query = _apply_date_filter(
            immunizations_query,
            Immunization.date_administered,
            parsed_date_from,
            parsed_date_to,
        )
        immunizations_query = _apply_sort(
            immunizations_query,
            sort,
            Immunization.date_administered,
            title_col=Immunization.vaccine_name,
        )

        immunizations, imm_count = _windowed_query(
            immunizations_query, Immunization.id, skip, limit
        )

        results["immunizations"] = SearchResultGroup(
            count=imm_count,
            items=[
                ImmunizationSearchItem(
                    id=imm.id,
                    type="immunization",
                    vaccine_name=imm.vaccine_name,
                    dose_number=imm.dose_number,
                    status=None,
                    administered_date=(
                        imm.date_administered.isoformat()
                        if imm.date_administered
                        else None
                    ),
                    tags=imm.tags or [],
                    highlight=imm.vaccine_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for imm in immunizations
            ],
        )
        total_count += imm_count

    # Search treatments
    if "treatments" in search_types:
        treatments_query = db.query(Treatment).filter(
            Treatment.patient_id == target_patient_id
        )
        if query_lower:
            treatments_query = treatments_query.filter(
                or_(
                    contains_ignore_case(Treatment.treatment_name, query_lower),
                    contains_ignore_case(Treatment.treatment_type, query_lower),
                    contains_ignore_case(Treatment.description, query_lower),
                    contains_ignore_case(Treatment.notes, query_lower),
                    _tag_text_filter(db, Treatment.tags, query_lower),
                )
            )

        treatments_query = _apply_date_filter(
            treatments_query, Treatment.start_date, parsed_date_from, parsed_date_to
        )
        treatments_query = _apply_sort(
            treatments_query,
            sort,
            Treatment.start_date,
            title_col=Treatment.treatment_name,
        )

        treatments, treat_count = _windowed_query(
            treatments_query, Treatment.id, skip, limit
        )

        results["treatments"] = SearchResultGroup(
            count=treat_count,
            items=[
                TreatmentSearchItem(
                    id=treat.id,
                    type="treatment",
                    treatment_name=treat.treatment_name,
                    treatment_type=treat.treatment_type,
                    description=treat.description,
                    status=treat.status,
                    start_date=(
                        treat.start_date.isoformat() if treat.start_date else None
                    ),
                    tags=treat.tags or [],
                    highlight=treat.treatment_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for treat in treatments
            ],
        )
        total_count += treat_count

    # Search encounters
    if "encounters" in search_types:
        encounters_query = db.query(Encounter).filter(
            Encounter.patient_id == target_patient_id
        )
        if query_lower:
            encounters_query = encounters_query.filter(
                or_(
                    contains_ignore_case(Encounter.visit_type, query_lower),
                    contains_ignore_case(Encounter.chief_complaint, query_lower),
                    contains_ignore_case(Encounter.notes, query_lower),
                    _tag_text_filter(db, Encounter.tags, query_lower),
                )
            )

        encounters_query = _apply_date_filter(
            encounters_query, Encounter.date, parsed_date_from, parsed_date_to
        )
        encounters_query = _apply_sort(
            encounters_query, sort, Encounter.date, title_col=Encounter.visit_type
        )

        encounters, enc_count = _windowed_query(
            encounters_query, Encounter.id, skip, limit
        )

        results["encounters"] = SearchResultGroup(
            count=enc_count,
            items=[
                EncounterSearchItem(
                    id=enc.id,
                    type="encounter",
                    visit_type=enc.visit_type,
                    chief_complaint=enc.chief_complaint,
                    reason=enc.reason,
                    encounter_date=enc.date.isoformat() if enc.date else None,
                    tags=enc.tags or [],
                    highlight=enc.visit_type or enc.reason or "Encounter",
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for enc in encounters
            ],
        )
        total_count += enc_count

    # Search allergies
    if "allergies" in search_types:
        allergies_query = db.query(Allergy).filter(
            Allergy.patient_id == target_patient_id
        )
        if query_lower:
            allergies_query = allergies_query.filter(
                or_(
                    contains_ignore_case(Allergy.allergen, query_lower),
                    contains_ignore_case(Allergy.reaction, query_lower),
                    contains_ignore_case(Allergy.notes, query_lower),
                    _tag_text_filter(db, Allergy.tags, query_lower),
                )
            )

        allergies_query = _apply_date_filter(
            allergies_query, Allergy.onset_date, parsed_date_from, parsed_date_to
        )
        allergies_query = _apply_sort(
            allergies_query, sort, Allergy.onset_date, title_col=Allergy.allergen
        )

        allergies, allergy_count = _windowed_query(
            allergies_query, Allergy.id, skip, limit
        )

        results["allergies"] = SearchResultGroup(
            count=allergy_count,
            items=[
                AllergySearchItem(
                    id=allergy.id,
                    type="allergy",
                    allergen=allergy.allergen,
                    reaction=allergy.reaction,
                    severity=allergy.severity,
                    identified_date=(
                        allergy.onset_date.isoformat() if allergy.onset_date else None
                    ),
                    tags=allergy.tags or [],
                    highlight=allergy.allergen,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for allergy in allergies
            ],
        )
        total_count += allergy_count

    # Search injuries (date_of_injury is nullable, so undated records sort last)
    if "injuries" in search_types:
        injuries_query = db.query(Injury).filter(Injury.patient_id == target_patient_id)
        if query_lower:
            injuries_query = injuries_query.filter(
                or_(
                    contains_ignore_case(Injury.injury_name, query_lower),
                    contains_ignore_case(Injury.body_part, query_lower),
                    contains_ignore_case(Injury.mechanism, query_lower),
                    contains_ignore_case(Injury.notes, query_lower),
                    _tag_text_filter(db, Injury.tags, query_lower),
                )
            )

        injuries_query = _apply_date_filter(
            injuries_query, Injury.date_of_injury, parsed_date_from, parsed_date_to
        )
        injuries_query = _apply_sort(
            injuries_query,
            sort,
            Injury.date_of_injury,
            title_col=Injury.injury_name,
            nulls_last=True,
        )

        injuries, injury_count = _windowed_query(injuries_query, Injury.id, skip, limit)

        results["injuries"] = SearchResultGroup(
            count=injury_count,
            items=[
                InjurySearchItem(
                    id=injury.id,
                    type="injury",
                    injury_name=injury.injury_name,
                    body_part=injury.body_part,
                    severity=injury.severity,
                    status=injury.status,
                    date_of_injury=(
                        injury.date_of_injury.isoformat()
                        if injury.date_of_injury
                        else None
                    ),
                    tags=injury.tags or [],
                    highlight=injury.injury_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for injury in injuries
            ],
        )
        total_count += injury_count

    # Search symptoms
    if "symptoms" in search_types:
        symptoms_query = db.query(Symptom).filter(
            Symptom.patient_id == target_patient_id
        )
        if query_lower:
            symptoms_query = symptoms_query.filter(
                or_(
                    contains_ignore_case(Symptom.symptom_name, query_lower),
                    contains_ignore_case(Symptom.general_notes, query_lower),
                    _tag_text_filter(db, Symptom.tags, query_lower),
                )
            )

        symptoms_query = _apply_date_filter(
            symptoms_query,
            Symptom.first_occurrence_date,
            parsed_date_from,
            parsed_date_to,
        )
        symptoms_query = _apply_sort(
            symptoms_query,
            sort,
            Symptom.first_occurrence_date,
            title_col=Symptom.symptom_name,
        )

        symptoms, symptom_count = _windowed_query(
            symptoms_query, Symptom.id, skip, limit
        )

        results["symptoms"] = SearchResultGroup(
            count=symptom_count,
            items=[
                SymptomSearchItem(
                    id=symptom.id,
                    type="symptom",
                    symptom_name=symptom.symptom_name,
                    category=symptom.category,
                    status=symptom.status,
                    first_occurrence_date=(
                        symptom.first_occurrence_date.isoformat()
                        if symptom.first_occurrence_date
                        else None
                    ),
                    tags=symptom.tags or [],
                    highlight=symptom.symptom_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for symptom in symptoms
            ],
        )
        total_count += symptom_count

    # Search medical equipment (prescribed_date is nullable, so undated sort last)
    if "medical_equipment" in search_types:
        equipment_query = db.query(MedicalEquipment).filter(
            MedicalEquipment.patient_id == target_patient_id
        )
        if query_lower:
            equipment_query = equipment_query.filter(
                or_(
                    contains_ignore_case(MedicalEquipment.equipment_name, query_lower),
                    contains_code_ignore_case(
                        MedicalEquipment.equipment_type, query_lower
                    ),
                    contains_ignore_case(MedicalEquipment.manufacturer, query_lower),
                    contains_ignore_case(MedicalEquipment.model_number, query_lower),
                    contains_ignore_case(MedicalEquipment.supplier, query_lower),
                    contains_ignore_case(MedicalEquipment.notes, query_lower),
                    _tag_text_filter(db, MedicalEquipment.tags, query_lower),
                )
            )

        equipment_query = _apply_date_filter(
            equipment_query,
            MedicalEquipment.prescribed_date,
            parsed_date_from,
            parsed_date_to,
        )
        equipment_query = _apply_sort(
            equipment_query,
            sort,
            MedicalEquipment.prescribed_date,
            title_col=MedicalEquipment.equipment_name,
            nulls_last=True,
        )

        equipment_items, equipment_count = _windowed_query(
            equipment_query, MedicalEquipment.id, skip, limit
        )

        results["medical_equipment"] = SearchResultGroup(
            count=equipment_count,
            items=[
                MedicalEquipmentSearchItem(
                    id=equipment.id,
                    type="medical_equipment",
                    equipment_name=equipment.equipment_name,
                    equipment_type=equipment.equipment_type,
                    manufacturer=equipment.manufacturer,
                    status=equipment.status,
                    prescribed_date=(
                        equipment.prescribed_date.isoformat()
                        if equipment.prescribed_date
                        else None
                    ),
                    tags=equipment.tags or [],
                    highlight=equipment.equipment_name,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for equipment in equipment_items
            ],
        )
        total_count += equipment_count

    if "blood_donations" in search_types:
        donations_query = db.query(BloodDonation).filter(
            BloodDonation.patient_id == target_patient_id
        )
        if query_lower:
            donations_query = donations_query.filter(
                or_(
                    contains_code_ignore_case(BloodDonation.donation_type, query_lower),
                    contains_ignore_case(BloodDonation.location, query_lower),
                    contains_ignore_case(BloodDonation.notes, query_lower),
                    _tag_text_filter(db, BloodDonation.tags, query_lower),
                )
            )

        donations_query = _apply_date_filter(
            donations_query,
            BloodDonation.donation_date,
            parsed_date_from,
            parsed_date_to,
        )
        donations_query = _apply_sort(
            donations_query,
            sort,
            BloodDonation.donation_date,
            title_col=BloodDonation.donation_type,
        )

        donations, donation_count = _windowed_query(
            donations_query, BloodDonation.id, skip, limit
        )

        results["blood_donations"] = SearchResultGroup(
            count=donation_count,
            items=[
                BloodDonationSearchItem(
                    id=donation.id,
                    type="blood_donation",
                    donation_type=donation.donation_type,
                    location=donation.location,
                    donation_date=(
                        donation.donation_date.isoformat()
                        if donation.donation_date
                        else None
                    ),
                    tags=donation.tags or [],
                    highlight=donation.donation_type,
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for donation in donations
            ],
        )
        total_count += donation_count

    if "imaging_studies" in search_types:
        studies_query = db.query(ImagingStudy).filter(
            ImagingStudy.patient_id == target_patient_id
        )
        if query_lower:
            studies_query = studies_query.filter(
                or_(
                    contains_ignore_case(ImagingStudy.title, query_lower),
                    contains_ignore_case(ImagingStudy.study_description, query_lower),
                    contains_ignore_case(ImagingStudy.body_part, query_lower),
                    contains_ignore_case(ImagingStudy.institution_name, query_lower),
                    contains_ignore_case(ImagingStudy.notes, query_lower),
                    contains_ignore_case(ImagingStudy.report_text, query_lower),
                    _tag_text_filter(db, ImagingStudy.tags, query_lower),
                )
            )

        studies_query = _apply_date_filter(
            studies_query, ImagingStudy.study_date, parsed_date_from, parsed_date_to
        )
        studies_query = _apply_sort(
            studies_query,
            sort,
            ImagingStudy.study_date,
            title_col=func.coalesce(ImagingStudy.title, ImagingStudy.study_description),
            nulls_last=True,
        )

        studies, study_count = _windowed_query(
            studies_query, ImagingStudy.id, skip, limit
        )

        results["imaging_studies"] = SearchResultGroup(
            count=study_count,
            items=[
                ImagingStudySearchItem(
                    id=study.id,
                    type="imaging_study",
                    title=study.title,
                    study_description=study.study_description,
                    modalities=study.modalities or [],
                    body_part=study.body_part,
                    study_date=(
                        study.study_date.isoformat() if study.study_date else None
                    ),
                    tags=study.tags or [],
                    highlight=study.study_description or "Imaging study",
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for study in studies
            ],
        )
        total_count += study_count

    # Search vitals (no tags column, no title sort)
    if "vitals" in search_types:
        vitals_query = db.query(Vitals).filter(Vitals.patient_id == target_patient_id)
        if query_lower:
            vitals_query = vitals_query.filter(
                contains_ignore_case(Vitals.notes, query_lower)
            )

        vitals_query = _apply_date_filter(
            vitals_query, Vitals.recorded_date, parsed_date_from, parsed_date_to
        )
        vitals_query = _apply_sort(vitals_query, sort, Vitals.recorded_date)

        vitals, vital_count = _windowed_query(vitals_query, Vitals.id, skip, limit)

        results["vitals"] = SearchResultGroup(
            count=vital_count,
            items=[
                VitalSearchItem(
                    id=vital.id,
                    type="vital",
                    systolic_bp=vital.systolic_bp,
                    diastolic_bp=vital.diastolic_bp,
                    heart_rate=vital.heart_rate,
                    temperature=vital.temperature,
                    weight=vital.weight,
                    recorded_date=(
                        vital.recorded_date.isoformat() if vital.recorded_date else None
                    ),
                    tags=getattr(vital, "tags", []),
                    highlight=(
                        f"BP: {vital.systolic_bp}/{vital.diastolic_bp}"
                        if vital.systolic_bp
                        else "Vitals"
                    ),
                    score=DEFAULT_SEARCH_SCORE,
                ).model_dump()
                for vital in vitals
            ],
        )
        total_count += vital_count

    # Step 1A fix: has_more must account for skip offset
    has_more = any(result.count > skip + limit for result in results.values())

    log_data_access(
        logger,
        request,
        target_patient_id,
        "read",
        "SearchResults",
        patient_id=target_patient_id,
        count=total_count,
        query=q,
        types_searched=list(results.keys()),
        results_by_type={k: v.count for k, v in results.items()},
    )

    return SearchResponse(
        query=q or "",
        total_count=total_count,
        results=results,
        pagination=PaginationInfo(skip=skip, limit=limit, has_more=has_more),
    )
