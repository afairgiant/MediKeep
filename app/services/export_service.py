"""
Export Service for Medical Records

This service handles the business logic for exporting patient medical data
in various formats including JSON, CSV, and PDF.
"""

import csv
import io
import json
from datetime import date
from typing import Any, Dict, List, Optional, Union

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.logging.config import get_logger
from app.core.utils.datetime_utils import (
    get_facility_today,
    get_utc_now,
    is_future_date,
)
from app.models.models import (
    Allergy,
    BloodDonation,
    Condition,
    EmergencyContact,
    Encounter,
    EncounterCondition,
    FamilyMember,
    Immunization,
    Injury,
    Insurance,
    LabResult,
    Medication,
    Patient,
    Pharmacy,
    Practitioner,
    Procedure,
    Symptom,
    Treatment,
    Vitals,
)
from app.models.associations import (
    EncounterImagingStudy,
    ImagingStudyCondition,
    ImagingStudyLabResult,
    ImagingStudyProcedure,
)
from app.models.imaging import ImagingStudy
from app.services.blood_donation_units import (
    HEMOGLOBIN_UNIT_LABELS,
    convert_hemoglobin_from_g_dl,
    resolve_hemoglobin_unit,
)
from app.core.config import settings
from app.services.export_attachments import ATTACHMENT_SOURCES, collect_attachments
from app.services.export_imaging_files import (
    ImagingExportTooLarge,
    collect_imaging_files,
    exports_imaging,
    imaging_files_size,
)
from app.services.patient_management import get_active_patient_for_user
from app.services.report_translations import get_translator
from app.utils.notes_markdown import (
    MARKDOWN_FIELDS_BY_SECTION,
    notes_to_reportlab_markup,
)

logger = get_logger(__name__, "app")


def format_file_size(size_bytes: Optional[int]) -> str:
    """Size in B, KB, MB, GB or TB with one decimal, or "Unknown size" when not positive."""
    if size_bytes is None or size_bytes <= 0:
        return "Unknown size"

    for unit in ["B", "KB", "MB", "GB"]:
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} TB"


# Unit labels for imperial and metric systems
UNIT_LABELS = {
    "imperial": {"weight": "lbs", "height": "inches", "temperature": "°F"},
    "metric": {"weight": "kg", "height": "cm", "temperature": "°C"},
}


# Card fields, per section, whose stored value comes from a fixed choice list and is
# translated in PDFs. Other fields (including same-named ones in other sections, such
# as vitals "location") are free text and must be rendered exactly as stored.
_CHOICE_FIELDS_BY_SECTION = {
    "medications": frozenset({"status", "medication_type", "route"}),
    "lab_results": frozenset({"status", "test_category", "test_type", "labs_result"}),
    "allergies": frozenset({"status", "severity"}),
    "conditions": frozenset({"status", "severity"}),
    "immunizations": frozenset({"route", "site"}),
    "procedures": frozenset(
        {"status", "outcome", "procedure_type", "procedure_setting", "anesthesia_type"}
    ),
    "treatments": frozenset(
        {"status", "mode", "treatment_type", "treatment_category", "frequency"}
    ),
    "encounters": frozenset({"priority", "visit_type", "location"}),
    "vitals": frozenset({"glucose_context"}),
    "symptoms": frozenset({"status", "severity"}),
    "injuries": frozenset({"status", "severity", "laterality"}),
    "insurance": frozenset({"status", "insurance_type", "relationship_to_holder"}),
    "medical_equipment": frozenset({"status", "equipment_type"}),
    "blood_donations": frozenset({"donation_type"}),
}

# Sections whose "relationship" / "gender" fields hold stored choice values
# Maximum records rendered per category in the PDF export
MAX_PDF_RECORDS_PER_SECTION = 250

_RELATIONSHIP_SECTIONS = frozenset({"family_history", "emergency_contacts"})
_GENDER_SECTIONS = frozenset({"family_history"})

# Insurance coverage_details keys that hold a choice (all other details are free text)
_INSURANCE_CHOICE_DETAIL_KEYS = frozenset(
    {"plan_type", "dental_plan_type", "vision_plan_type", "prescription_plan_type"}
)

# Vitals fields whose unit label is exported in a sibling field
_VITAL_UNIT_FIELDS = {
    "temperature": "temperature_unit",
    "weight": "weight_unit",
    "height": "height_unit",
    "hemoglobin": "hemoglobin_unit",
}


class UnitConverter:
    """Utility class for converting between imperial and metric units."""

    @staticmethod
    def lbs_to_kg(pounds: Optional[float]) -> Optional[float]:
        """Convert pounds to kilograms."""
        if pounds is None:
            return None
        return round(float(pounds) * 0.453592, 1)

    @staticmethod
    def inches_to_cm(inches: Optional[float]) -> Optional[float]:
        """Convert inches to centimeters."""
        if inches is None:
            return None
        return round(float(inches) * 2.54, 1)

    @staticmethod
    def fahrenheit_to_celsius(fahrenheit: Optional[float]) -> Optional[float]:
        """Convert Fahrenheit to Celsius."""
        if fahrenheit is None:
            return None
        return round((float(fahrenheit) - 32) * 5 / 9, 1)

    @staticmethod
    def calculate_bmi(
        weight_kg: Optional[float], height_cm: Optional[float]
    ) -> Optional[float]:
        """Calculate BMI from metric units (kg and cm)."""
        if weight_kg is None or height_cm is None:
            return None
        if height_cm <= 0:
            return None
        # BMI = weight(kg) / height(m)^2
        height_m = float(height_cm) / 100
        return round(float(weight_kg) / (height_m * height_m), 1)

    @staticmethod
    def get_unit_labels(unit_system: str) -> Dict[str, str]:
        """Get unit labels for a given unit system."""
        return UNIT_LABELS.get(unit_system, UNIT_LABELS["imperial"])


class ExportService:
    """Service for exporting patient medical data in various formats."""

    def __init__(self, db: Session):
        self.db = db

    async def export_patient_data(
        self,
        user_id: int,
        format: str,
        scope: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        include_patient_info: bool = True,
        unit_system: str = "imperial",
        language: str = "en",
        date_format: str = "mdy",
        hemoglobin_unit: Optional[str] = None,
    ) -> Dict[str, Union[Any, List[Dict[str, Any]]]]:
        """
        Export patient data based on specified parameters.

        Args:
            user_id: ID of the user requesting export
            format: Export format (json, csv, pdf)
            scope: Data scope (all, medications, lab_results, etc.)
            start_date: Filter records from this date
            end_date: Filter records up to this date
            attachments: Files from ``get_attachments`` that go with the export. Each
                exported record then gets an ``attached_files`` entry listing its files.
                None means the export has no attachments.
            include_patient_info: Whether to include patient information
            unit_system: Unit system for measurements ('imperial' or 'metric')
            hemoglobin_unit: Unit for blood donation hemoglobin (defaults to g/dL)

        Returns:
            Dictionary containing exported data
        """
        try:
            patient = get_active_patient_for_user(
                self.db,
                user_id,
                joinedload(Patient.practitioner).joinedload(Practitioner.specialty_rel),
            )
            if not patient:
                raise ValueError("No active patient available")

            # Validate unit_system
            if unit_system not in ("imperial", "metric"):
                unit_system = "imperial"

            export_data = {
                "export_metadata": {
                    "generated_at": get_utc_now().isoformat(),
                    "format": format,
                    "scope": scope,
                    "include_files": attachments is not None,
                    "has_attachments": any(
                        scope == "all" or a["scope"] == scope for a in attachments or []
                    ),
                    "include_patient_info": include_patient_info,
                    "unit_system": unit_system,
                    "language": language,
                    "date_format": date_format,
                    "date_range": {
                        "start": start_date.isoformat() if start_date else None,
                        "end": end_date.isoformat() if end_date else None,
                    },
                },
            }

            # Conditionally include patient info
            if include_patient_info:
                export_data["patient_info"] = self._get_patient_info(
                    patient, unit_system
                )

            # Export based on scope
            if scope == "all":
                export_data.update(
                    await self._export_all_data(
                        patient,
                        start_date,
                        end_date,
                        unit_system,
                        hemoglobin_unit,
                    )
                )
            elif scope == "medications":
                medications_data = self._export_medications(
                    patient, start_date, end_date
                )
                export_data["medications"] = medications_data
                logger.info(
                    f"Medications export: found {len(medications_data)} records"
                )
                if medications_data:
                    logger.info(f"First medication sample: {medications_data[0]}")
                else:
                    logger.info("No medications found for export")
            elif scope == "lab_results":
                export_data["lab_results"] = self._export_lab_results(
                    patient, start_date, end_date
                )
            elif scope == "allergies":
                export_data["allergies"] = self._export_allergies(
                    patient, start_date, end_date
                )
            elif scope == "conditions":
                export_data["conditions"] = self._export_conditions(
                    patient, start_date, end_date
                )
            elif scope == "immunizations":
                export_data["immunizations"] = self._export_immunizations(
                    patient, start_date, end_date
                )
            elif scope == "procedures":
                export_data["procedures"] = self._export_procedures(
                    patient, start_date, end_date
                )
            elif scope == "treatments":
                export_data["treatments"] = self._export_treatments(
                    patient, start_date, end_date
                )
            elif scope == "encounters":
                export_data["encounters"] = self._export_encounters(
                    patient, start_date, end_date
                )
            elif scope == "vitals":
                export_data["vitals"] = self._export_vitals(
                    patient, start_date, end_date, unit_system
                )
            elif scope == "emergency_contacts":
                export_data["emergency_contacts"] = self._export_emergency_contacts(
                    patient, start_date, end_date
                )
            elif scope == "practitioners":
                export_data["practitioners"] = self._export_practitioners(
                    patient, start_date, end_date
                )
            elif scope == "pharmacies":
                export_data["pharmacies"] = self._export_pharmacies(
                    patient, start_date, end_date
                )
            elif scope == "symptoms":
                export_data["symptoms"] = self._export_symptoms(
                    patient, start_date, end_date
                )
            elif scope == "injuries":
                export_data["injuries"] = self._export_injuries(
                    patient, start_date, end_date
                )
            elif scope == "family_history":
                export_data["family_history"] = self._export_family_history(
                    patient, start_date, end_date
                )
            elif scope == "insurance":
                export_data["insurance"] = self._export_insurance(
                    patient, start_date, end_date
                )
            elif scope == "medical_equipment":
                export_data["medical_equipment"] = self._export_medical_equipment(
                    patient, start_date, end_date
                )
            elif scope == "blood_donations":
                export_data["blood_donations"] = self._export_blood_donations(
                    patient, start_date, end_date, unit_system, hemoglobin_unit
                )
            elif scope == "imaging_studies":
                export_data["imaging_studies"] = self._export_imaging_studies(
                    patient, start_date, end_date
                )
            else:
                raise ValueError(f"Unsupported export scope: {scope}")

            if attachments is not None:
                self._add_attachment_listings(export_data, attachments)

            logger.info(f"Successfully exported {scope} data for patient {patient.id}")

            # Always return the dictionary data - let the API endpoint handle format conversion
            return export_data

        except Exception as e:
            logger.error(f"Export failed for user {user_id}: {str(e)}")
            raise

    def _get_patient_info(
        self, patient: Patient, unit_system: str = "imperial"
    ) -> Dict[str, Any]:
        """Get basic patient information with unit conversion."""
        # Get unit labels for the selected system
        unit_labels = UnitConverter.get_unit_labels(unit_system)

        # Convert height and weight based on unit system
        if unit_system == "metric":
            height_value = UnitConverter.inches_to_cm(patient.height)
            weight_value = UnitConverter.lbs_to_kg(patient.weight)
        else:
            height_value = patient.height
            weight_value = patient.weight

        return {
            "id": patient.id,
            "first_name": patient.first_name,
            "last_name": patient.last_name,
            "birth_date": (
                patient.birth_date.isoformat()
                if patient.birth_date is not None
                else None
            ),
            "blood_type": patient.blood_type,
            "height": height_value,
            "height_unit": unit_labels["height"],
            "weight": weight_value,
            "weight_unit": unit_labels["weight"],
            "gender": patient.gender,
            "address": patient.address,
            "primary_physician": (
                {
                    "name": patient.practitioner.name if patient.practitioner else None,
                    "specialty": (
                        patient.practitioner.specialty if patient.practitioner else None
                    ),
                    "practice": (
                        patient.practitioner.practice if patient.practitioner else None
                    ),
                }
                if patient.practitioner
                else None
            ),
        }

    async def _export_all_data(
        self,
        patient: Patient,
        start_date: Optional[date],
        end_date: Optional[date],
        unit_system: str = "imperial",
        hemoglobin_unit: Optional[str] = None,
    ) -> Dict[str, Union[Any, List[Dict[str, Any]]]]:
        """Export all patient data."""
        return {
            "medications": self._export_medications(patient, start_date, end_date),
            "lab_results": self._export_lab_results(patient, start_date, end_date),
            "allergies": self._export_allergies(patient, start_date, end_date),
            "conditions": self._export_conditions(patient, start_date, end_date),
            "immunizations": self._export_immunizations(patient, start_date, end_date),
            "procedures": self._export_procedures(patient, start_date, end_date),
            "treatments": self._export_treatments(patient, start_date, end_date),
            "encounters": self._export_encounters(patient, start_date, end_date),
            "vitals": self._export_vitals(patient, start_date, end_date, unit_system),
            "emergency_contacts": self._export_emergency_contacts(
                patient, start_date, end_date
            ),
            "practitioners": self._export_practitioners(patient, start_date, end_date),
            "pharmacies": self._export_pharmacies(patient, start_date, end_date),
            "symptoms": self._export_symptoms(patient, start_date, end_date),
            "injuries": self._export_injuries(patient, start_date, end_date),
            "family_history": self._export_family_history(
                patient, start_date, end_date
            ),
            "insurance": self._export_insurance(patient, start_date, end_date),
            "medical_equipment": self._export_medical_equipment(
                patient, start_date, end_date
            ),
            "blood_donations": self._export_blood_donations(
                patient, start_date, end_date, unit_system, hemoglobin_unit
            ),
            "imaging_studies": self._export_imaging_studies(
                patient, start_date, end_date
            ),
        }

    @staticmethod
    def _date_filter_column(model):
        """The column a date range filters ``model`` on, or None when it has no date."""
        if hasattr(model, "date"):
            return model.date
        if hasattr(model, "effective_period_start"):  # Medication model
            return model.effective_period_start
        if hasattr(model, "date_administered"):  # Immunization model
            return model.date_administered
        if hasattr(model, "onset_date"):  # Condition and Allergy models
            return model.onset_date
        if hasattr(model, "ordered_date"):  # LabResult model
            return model.ordered_date
        if hasattr(model, "start_date"):  # Treatment model
            return model.start_date
        if hasattr(model, "recorded_date"):  # Vitals model
            return model.recorded_date
        if hasattr(model, "prescribed_date"):  # MedicalEquipment model
            return model.prescribed_date
        if hasattr(model, "donation_date"):  # BloodDonation model
            return model.donation_date
        if hasattr(model, "study_date"):  # ImagingStudy model
            return model.study_date
        if hasattr(model, "created_at"):
            return model.created_at
        return None

    def _apply_date_filter(
        self, query, model, start_date: Optional[date], end_date: Optional[date]
    ):
        """Apply date filtering to a query if start_date or end_date are provided."""
        date_field = self._date_filter_column(model)

        if date_field is None:
            return query

        if start_date:
            query = query.filter(date_field >= start_date)
        if end_date:
            query = query.filter(date_field <= end_date)
        return query

    def _export_medications(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export medications data."""
        from app.models.models import ConditionMedication

        query = (
            self.db.query(Medication)
            .options(joinedload(Medication.practitioner))
            .options(joinedload(Medication.pharmacy))
            .options(
                selectinload(Medication.condition_relationships).joinedload(
                    ConditionMedication.condition
                )
            )
            .filter(Medication.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Medication, start_date, end_date)
        medications = query.all()

        result = []
        for med in medications:
            associated_conditions = [
                {
                    "condition_id": rel.condition_id,
                    "condition_name": (
                        rel.condition.condition_name if rel.condition else None
                    ),
                    "relevance_note": rel.relevance_note,
                }
                for rel in med.condition_relationships
                if rel.condition is not None
            ]
            result.append(
                {
                    "id": med.id,
                    "medication_name": med.medication_name,
                    "alternative_name": med.alternative_name,
                    "medication_type": med.medication_type,
                    "dosage": med.dosage,
                    "frequency": med.frequency,
                    "route": med.route,
                    "indication": med.indication,
                    "start_date": (
                        med.effective_period_start.isoformat()
                        if med.effective_period_start is not None
                        else None
                    ),
                    "end_date": (
                        med.effective_period_end.isoformat()
                        if med.effective_period_end is not None
                        else None
                    ),
                    "status": med.status,
                    "prescribed_by": (
                        med.practitioner.name if med.practitioner else None
                    ),
                    "pharmacy": med.pharmacy.name if med.pharmacy else None,
                    "side_effects": med.side_effects,
                    "notes": med.notes,
                    "tags": med.tags,
                    "associated_conditions": associated_conditions,
                }
            )
        return result

    def _export_lab_results(
        self,
        patient: Patient,
        start_date: Optional[date],
        end_date: Optional[date],
    ) -> List[Dict[str, Any]]:
        """Export lab results data."""

        query = (
            self.db.query(LabResult)
            .options(joinedload(LabResult.practitioner))
            .options(selectinload(LabResult.test_components))
            .filter(LabResult.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, LabResult, start_date, end_date)
        lab_results = query.all()

        results_data = []
        for result in lab_results:
            result_dict = {
                "id": result.id,
                "test_name": result.test_name,
                "test_code": result.test_code,
                "test_category": result.test_category,
                "test_type": result.test_type,
                "facility": result.facility,
                "status": result.status,
                "labs_result": result.labs_result,
                "ordered_date": (
                    result.ordered_date.isoformat()
                    if result.ordered_date is not None
                    else None
                ),
                "completed_date": (
                    result.completed_date.isoformat()
                    if result.completed_date is not None
                    else None
                ),
                "ordered_by": result.practitioner.name if result.practitioner else None,
                "notes": result.notes,
                "tags": result.tags,
            }

            # Add test components (actual result values)
            if result.test_components:
                sorted_components = sorted(
                    result.test_components,
                    key=lambda c: (c.display_order or 999, c.test_name or "", c.id),
                )
                components = []
                for comp in sorted_components:
                    comp_data = {
                        "test_name": comp.test_name,
                        "abbreviation": comp.abbreviation,
                        "result_type": comp.result_type,
                        "value": comp.value,
                        "qualitative_value": comp.qualitative_value,
                        "unit": comp.unit,
                        "ref_range_min": comp.ref_range_min,
                        "ref_range_max": comp.ref_range_max,
                        "ref_range_text": comp.ref_range_text,
                        "status": comp.status,
                        "category": comp.category,
                    }
                    components.append(comp_data)
                result_dict["test_components"] = components

            results_data.append(result_dict)

        return results_data

    def get_attachments(
        self,
        user_id: int,
        scopes: List[str],
        start_date: Optional[date],
        end_date: Optional[date],
    ) -> List[Dict[str, Any]]:
        """Files attached to the records ``scopes`` export for the active patient.

        Each file carries its ``zip_path``. A local file missing on disk is still
        returned, with ``file_path`` None, so the export can report that it was left out.
        """
        patient = get_active_patient_for_user(self.db, user_id)
        if not patient:
            return []
        return collect_attachments(
            self.db,
            patient.id,
            scopes,
            start_date,
            end_date,
            self._date_filter_column,
        )

    def get_imaging_files(
        self,
        user_id: int,
        scopes: List[str],
        start_date: Optional[date],
        end_date: Optional[date],
    ) -> List[Dict[str, Any]]:
        """DICOM files of the imaging studies ``scopes`` export for the active patient.

        Raises ImagingExportTooLarge when their stored size is over
        IMAGING_EXPORT_MAX_SIZE.
        """
        if not exports_imaging(scopes):
            return []
        patient = get_active_patient_for_user(self.db, user_id)
        if not patient:
            return []
        studies = self._apply_date_filter(
            self._imaging_studies(patient.id), ImagingStudy, start_date, end_date
        )
        _, total_bytes = imaging_files_size(studies)
        if total_bytes > settings.IMAGING_EXPORT_MAX_SIZE:
            raise ImagingExportTooLarge(total_bytes, settings.IMAGING_EXPORT_MAX_SIZE)
        return collect_imaging_files(studies)

    def _imaging_studies(self, patient_id: int):
        return self.db.query(ImagingStudy).filter(ImagingStudy.patient_id == patient_id)

    def _add_attachment_listings(
        self, export_data: Dict[str, Any], attachments: List[Dict[str, Any]]
    ) -> None:
        """Give each exported record of an attachable scope an ``attached_files`` list.

        Each entry holds ``zip_path``, ``file_name``, ``file_type`` and ``file_size``
        (bytes) as separate values; the list is empty when the record has no files.
        """
        files_by_record: Dict[tuple, List[Dict[str, Any]]] = {}
        for attachment in attachments:
            files_by_record.setdefault(
                (attachment["scope"], attachment["record_id"]), []
            ).append(attachment)

        for source in ATTACHMENT_SOURCES:
            records = export_data.get(source.scope)
            if not isinstance(records, list):
                continue
            for record in records:
                record["attached_files"] = [
                    {
                        "zip_path": f["zip_path"],
                        "file_name": f["file_name"],
                        "file_type": f["file_type"],
                        "file_size": f["file_size"],
                    }
                    for f in files_by_record.get((source.scope, record["id"]), [])
                ]

    def _export_allergies(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export allergies data."""
        query = self.db.query(Allergy).filter(Allergy.patient_id == patient.id)
        query = self._apply_date_filter(query, Allergy, start_date, end_date)
        allergies = query.all()
        return [
            {
                "id": allergy.id,
                "allergen": allergy.allergen,
                "reaction": allergy.reaction,
                "severity": allergy.severity,
                "onset_date": (
                    allergy.onset_date.isoformat()
                    if allergy.onset_date is not None
                    else None
                ),
                "status": allergy.status,
                "notes": allergy.notes,
                "tags": allergy.tags,
            }
            for allergy in allergies
        ]

    def _export_conditions(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export conditions data."""
        from app.models.models import ConditionMedication

        query = (
            self.db.query(Condition)
            .options(joinedload(Condition.practitioner))
            .options(
                selectinload(Condition.medication_relationships).joinedload(
                    ConditionMedication.medication
                )
            )
            .options(
                selectinload(Condition.encounter_relationships).joinedload(
                    EncounterCondition.encounter
                )
            )
            .filter(Condition.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Condition, start_date, end_date)
        conditions = query.all()

        result = []
        for condition in conditions:
            associated_medications = [
                {
                    "medication_id": rel.medication_id,
                    "medication_name": (
                        rel.medication.medication_name if rel.medication else None
                    ),
                    "relevance_note": rel.relevance_note,
                }
                for rel in condition.medication_relationships
                if rel.medication is not None
            ]
            linked_visits = sorted(
                (
                    rel
                    for rel in condition.encounter_relationships
                    if rel.encounter is not None
                    and rel.encounter.patient_id == condition.patient_id
                ),
                key=lambda rel: (rel.encounter.date, rel.encounter_id),
                reverse=True,
            )
            associated_visits = [
                {
                    "visit_id": rel.encounter_id,
                    "reason": rel.encounter.reason,
                    "date": rel.encounter.date.isoformat(),
                    "relevance_note": rel.relevance_note,
                }
                for rel in linked_visits
            ]
            result.append(
                {
                    "id": condition.id,
                    "condition_name": condition.condition_name,
                    "diagnosis": condition.diagnosis,
                    "status": condition.status,
                    "onset_date": (
                        condition.onset_date.isoformat()
                        if condition.onset_date is not None
                        else None
                    ),
                    "end_date": (
                        condition.end_date.isoformat()
                        if condition.end_date is not None
                        else None
                    ),
                    "severity": condition.severity,
                    "icd10_code": condition.icd10_code,
                    "snomed_code": condition.snomed_code,
                    "code_description": condition.code_description,
                    "diagnosed_by": (
                        condition.practitioner.name if condition.practitioner else None
                    ),
                    "notes": condition.notes,
                    "tags": condition.tags,
                    "associated_medications": associated_medications,
                    "associated_visits": associated_visits,
                }
            )
        return result

    def _export_immunizations(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export immunizations data."""
        query = (
            self.db.query(Immunization)
            .options(joinedload(Immunization.practitioner))
            .filter(Immunization.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Immunization, start_date, end_date)
        immunizations = query.all()
        return [
            {
                "id": imm.id,
                "vaccine_name": imm.vaccine_name,
                "date_administered": (
                    imm.date_administered.isoformat()
                    if imm.date_administered is not None
                    else None
                ),
                "dose_number": imm.dose_number,
                "lot_number": imm.lot_number,
                "manufacturer": imm.manufacturer,
                "site": imm.site,
                "route": imm.route,
                "expiration_date": (
                    imm.expiration_date.isoformat()
                    if imm.expiration_date is not None
                    else None
                ),
                "administered_by": imm.practitioner.name if imm.practitioner else None,
                "vaccine_trade_name": imm.vaccine_trade_name,
                "ndc_number": imm.ndc_number,
                "location": imm.location,
                "notes": imm.notes,
                "tags": imm.tags,
            }
            for imm in immunizations
        ]

    def _export_procedures(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export procedures data."""
        query = (
            self.db.query(Procedure)
            .options(joinedload(Procedure.practitioner))
            .filter(Procedure.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Procedure, start_date, end_date)
        procedures = query.all()
        return [
            {
                "id": proc.id,
                "procedure_name": proc.procedure_name,
                "code": proc.procedure_code,
                "date": proc.date.isoformat() if proc.date is not None else None,
                "description": proc.description,
                "status": proc.status,
                "performed_by": proc.practitioner.name if proc.practitioner else None,
                "facility": proc.facility,
                "procedure_type": proc.procedure_type,
                "outcome": proc.outcome,
                "procedure_setting": proc.procedure_setting,
                "procedure_complications": proc.procedure_complications,
                "procedure_duration": proc.procedure_duration,
                "anesthesia_type": proc.anesthesia_type,
                "anesthesia_notes": proc.anesthesia_notes,
                "notes": proc.notes,
                "tags": proc.tags,
            }
            for proc in procedures
        ]

    def _export_treatments(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export treatments data."""
        query = (
            self.db.query(Treatment)
            .options(joinedload(Treatment.practitioner))
            .filter(Treatment.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Treatment, start_date, end_date)
        treatments = query.all()
        return [
            {
                "id": treatment.id,
                "treatment_name": treatment.treatment_name,
                "treatment_type": treatment.treatment_type,
                "start_date": (
                    treatment.start_date.isoformat()
                    if treatment.start_date is not None
                    else None
                ),
                "end_date": (
                    treatment.end_date.isoformat()
                    if treatment.end_date is not None
                    else None
                ),
                "status": treatment.status,
                "treatment_category": treatment.treatment_category,
                "frequency": treatment.frequency,
                "outcome": treatment.outcome,
                "description": treatment.description,
                "location": treatment.location,
                "prescribed_by": (
                    treatment.practitioner.name if treatment.practitioner else None
                ),
                "dosage": treatment.dosage,
                "mode": treatment.mode,
                "notes": treatment.notes,
                "tags": treatment.tags,
            }
            for treatment in treatments
        ]

    def _export_encounters(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export encounters data."""
        query = (
            self.db.query(Encounter)
            .options(joinedload(Encounter.practitioner))
            .options(
                selectinload(Encounter.condition_relationships).joinedload(
                    EncounterCondition.condition
                )
            )
            .filter(Encounter.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Encounter, start_date, end_date)
        encounters = query.all()
        today = get_facility_today()
        return [
            {
                "id": encounter.id,
                "date": (
                    encounter.date.isoformat() if encounter.date is not None else None
                ),
                "time": (
                    encounter.visit_time.strftime("%H:%M")
                    if encounter.visit_time is not None
                    else None
                ),
                "reason": encounter.reason,
                "visit_type": encounter.visit_type,
                "chief_complaint": encounter.chief_complaint,
                "diagnosis": encounter.diagnosis,
                "treatment_plan": encounter.treatment_plan,
                "follow_up_instructions": encounter.follow_up_instructions,
                "duration_minutes": encounter.duration_minutes,
                "location": encounter.location,
                "priority": encounter.priority,
                "practitioner": (
                    encounter.practitioner.name if encounter.practitioner else None
                ),
                "associated_conditions": [
                    {
                        "condition_id": rel.condition_id,
                        "condition_name": (
                            rel.condition.condition_name or rel.condition.diagnosis
                        ),
                        "relevance_note": rel.relevance_note,
                    }
                    for rel in sorted(
                        encounter.condition_relationships, key=lambda rel: rel.id
                    )
                    if rel.condition is not None
                ],
                "notes": encounter.notes,
                "tags": encounter.tags,
                "upcoming": is_future_date(encounter.date, today),
            }
            for encounter in encounters
        ]

    def _export_vitals(
        self,
        patient: Patient,
        start_date: Optional[date],
        end_date: Optional[date],
        unit_system: str = "imperial",
    ) -> List[Dict[str, Any]]:
        """Export vitals data with unit conversion."""
        query = (
            self.db.query(Vitals)
            .options(joinedload(Vitals.practitioner))
            .filter(Vitals.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, Vitals, start_date, end_date)
        vitals = query.all()

        # Get unit labels
        unit_labels = UnitConverter.get_unit_labels(unit_system)

        result = []
        for vital in vitals:
            # Convert measurements based on unit system
            if unit_system == "metric":
                temperature_value = UnitConverter.fahrenheit_to_celsius(
                    vital.temperature
                )
                weight_value = UnitConverter.lbs_to_kg(vital.weight)
                height_value = UnitConverter.inches_to_cm(vital.height)
                # Recalculate BMI using metric values
                bmi_value = UnitConverter.calculate_bmi(weight_value, height_value)
            else:
                temperature_value = vital.temperature
                weight_value = vital.weight
                height_value = vital.height
                bmi_value = vital.bmi

            result.append(
                {
                    "id": vital.id,
                    "recorded_date": (
                        vital.recorded_date.isoformat() if vital.recorded_date else None
                    ),
                    "systolic_bp": vital.systolic_bp,
                    "diastolic_bp": vital.diastolic_bp,
                    "heart_rate": vital.heart_rate,
                    "temperature": temperature_value,
                    "temperature_unit": unit_labels["temperature"],
                    "weight": weight_value,
                    "weight_unit": unit_labels["weight"],
                    "height": height_value,
                    "height_unit": unit_labels["height"],
                    "oxygen_saturation": vital.oxygen_saturation,
                    "respiratory_rate": vital.respiratory_rate,
                    "blood_glucose": vital.blood_glucose,
                    "a1c": vital.a1c,
                    "glucose_context": vital.glucose_context,
                    "bmi": bmi_value,
                    "pain_scale": vital.pain_scale,
                    "location": vital.location,
                    "device_used": vital.device_used,
                    "import_source": vital.import_source,
                    "recorded_by": (
                        vital.practitioner.name if vital.practitioner else None
                    ),
                    "notes": vital.notes,
                }
            )

        return result

    def _export_emergency_contacts(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export emergency contacts for a patient."""
        query = (
            self.db.query(EmergencyContact)
            .filter(EmergencyContact.patient_id == patient.id)
            .order_by(EmergencyContact.is_primary.desc(), EmergencyContact.name)
        )

        # Emergency contacts have created_at field, so we can apply date filtering
        query = self._apply_date_filter(query, EmergencyContact, start_date, end_date)
        contacts = query.all()

        return [
            {
                "id": contact.id,
                "name": contact.name,
                "relationship": contact.relationship,
                "phone_number": contact.phone_number,
                "secondary_phone": contact.secondary_phone,
                "email": contact.email,
                "is_primary": contact.is_primary,
                "is_active": contact.is_active,
                "address": contact.address,
                "notes": contact.notes,
                "created_at": (
                    contact.created_at.isoformat() if contact.created_at else None
                ),
                "updated_at": (
                    contact.updated_at.isoformat() if contact.updated_at else None
                ),
            }
            for contact in contacts
        ]

    def _export_practitioners(
        self, patient: Patient, _start_date: Optional[date], _end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export practitioners related to a patient's care."""
        # Get practitioners that are related to this patient through various associations
        practitioner_ids = set()

        # Primary care physician
        if patient.physician_id:
            practitioner_ids.add(patient.physician_id)

        # Practitioners from medications
        med_practitioners = (
            self.db.query(Medication.practitioner_id)
            .filter(
                Medication.patient_id == patient.id,
                Medication.practitioner_id.isnot(None),
            )
            .distinct()
        )
        for (practitioner_id,) in med_practitioners:
            practitioner_ids.add(practitioner_id)

        # Practitioners from encounters
        encounter_practitioners = (
            self.db.query(Encounter.practitioner_id)
            .filter(
                Encounter.patient_id == patient.id,
                Encounter.practitioner_id.isnot(None),
            )
            .distinct()
        )
        for (practitioner_id,) in encounter_practitioners:
            practitioner_ids.add(practitioner_id)

        # Practitioners from lab results
        lab_practitioners = (
            self.db.query(LabResult.practitioner_id)
            .filter(
                LabResult.patient_id == patient.id,
                LabResult.practitioner_id.isnot(None),
            )
            .distinct()
        )
        for (practitioner_id,) in lab_practitioners:
            practitioner_ids.add(practitioner_id)

        # Get all practitioners
        if not practitioner_ids:
            return []

        practitioners = (
            self.db.query(Practitioner)
            .options(joinedload(Practitioner.specialty_rel))
            .filter(Practitioner.id.in_(practitioner_ids))
            .order_by(Practitioner.name)
            .all()
        )

        return [
            {
                "id": practitioner.id,
                "name": practitioner.name,
                "specialty": practitioner.specialty,
                "practice": practitioner.practice,
                "phone_number": practitioner.phone_number,
                "website": practitioner.website,
                "rating": practitioner.rating,
                "is_primary_physician": practitioner.id == patient.physician_id,
            }
            for practitioner in practitioners
        ]

    def _export_pharmacies(
        self, patient: Patient, _start_date: Optional[date], _end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export pharmacies related to a patient's medications."""
        # Get pharmacies that are related to this patient through medications
        pharmacy_ids = (
            self.db.query(Medication.pharmacy_id)
            .filter(
                Medication.patient_id == patient.id, Medication.pharmacy_id.isnot(None)
            )
            .distinct()
        )

        pharmacy_id_list = [pid for (pid,) in pharmacy_ids]

        if not pharmacy_id_list:
            return []

        pharmacies = (
            self.db.query(Pharmacy)
            .filter(Pharmacy.id.in_(pharmacy_id_list))
            .order_by(Pharmacy.name)
            .all()
        )

        return [
            {
                "id": pharmacy.id,
                "name": pharmacy.name,
                "brand": pharmacy.brand,
                "street_address": pharmacy.street_address,
                "city": pharmacy.city,
                "state": pharmacy.state,
                "zip_code": pharmacy.zip_code,
                "country": pharmacy.country,
                "store_number": pharmacy.store_number,
                "phone_number": pharmacy.phone_number,
                "fax_number": pharmacy.fax_number,
                "email": pharmacy.email,
                "website": pharmacy.website,
                "hours": pharmacy.hours,
                "drive_through": pharmacy.drive_through,
                "twenty_four_hour": pharmacy.twenty_four_hour,
                "specialty_services": pharmacy.specialty_services,
                "created_at": (
                    pharmacy.created_at.isoformat() if pharmacy.created_at else None
                ),
                "updated_at": (
                    pharmacy.updated_at.isoformat() if pharmacy.updated_at else None
                ),
            }
            for pharmacy in pharmacies
        ]

    def _export_symptoms(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export symptoms data with occurrences."""
        query = (
            self.db.query(Symptom)
            .options(joinedload(Symptom.occurrences))
            .filter(Symptom.patient_id == patient.id)
        )
        if start_date:
            query = query.filter(Symptom.first_occurrence_date >= start_date)
        if end_date:
            query = query.filter(Symptom.first_occurrence_date <= end_date)

        symptoms = query.order_by(Symptom.symptom_name).all()

        logger.info(f"Successfully exported symptoms data for patient {patient.id}")

        return [
            {
                "id": symptom.id,
                "symptom_name": symptom.symptom_name,
                "category": symptom.category,
                "status": symptom.status,
                "is_chronic": symptom.is_chronic,
                "first_occurrence_date": (
                    symptom.first_occurrence_date.isoformat()
                    if symptom.first_occurrence_date
                    else None
                ),
                "last_occurrence_date": (
                    symptom.last_occurrence_date.isoformat()
                    if symptom.last_occurrence_date
                    else None
                ),
                "typical_triggers": symptom.typical_triggers,
                "general_notes": symptom.general_notes,
                "tags": symptom.tags,
                "occurrence_count": (
                    len(symptom.occurrences) if symptom.occurrences else 0
                ),
                "occurrences": [
                    {
                        "id": occ.id,
                        "occurrence_date": (
                            occ.occurrence_date.isoformat()
                            if occ.occurrence_date
                            else None
                        ),
                        "severity": occ.severity,
                        "pain_scale": occ.pain_scale,
                        "duration": occ.duration,
                        "time_of_day": occ.time_of_day,
                        "location": occ.location,
                        "triggers": occ.triggers,
                        "relief_methods": occ.relief_methods,
                        "associated_symptoms": occ.associated_symptoms,
                        "impact_level": occ.impact_level,
                        "resolved_date": (
                            occ.resolved_date.isoformat() if occ.resolved_date else None
                        ),
                        "resolution_notes": occ.resolution_notes,
                        "notes": occ.notes,
                    }
                    for occ in (symptom.occurrences or [])
                ],
            }
            for symptom in symptoms
        ]

    def _export_injuries(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export injuries data."""
        query = (
            self.db.query(Injury)
            .options(joinedload(Injury.injury_type))
            .options(joinedload(Injury.practitioner))
            .filter(Injury.patient_id == patient.id)
        )
        if start_date:
            query = query.filter(Injury.date_of_injury >= start_date)
        if end_date:
            query = query.filter(Injury.date_of_injury <= end_date)

        injuries = query.order_by(Injury.date_of_injury.desc()).all()

        logger.info(f"Successfully exported injuries data for patient {patient.id}")

        return [
            {
                "id": injury.id,
                "injury_name": injury.injury_name,
                "injury_type": (
                    injury.injury_type.name if injury.injury_type else None
                ),
                "body_part": injury.body_part,
                "laterality": injury.laterality,
                "date_of_injury": (
                    injury.date_of_injury.isoformat() if injury.date_of_injury else None
                ),
                "mechanism": injury.mechanism,
                "severity": injury.severity,
                "status": injury.status,
                "treatment_received": injury.treatment_received,
                "recovery_notes": injury.recovery_notes,
                "practitioner": (
                    injury.practitioner.name if injury.practitioner else None
                ),
                "notes": injury.notes,
                "tags": injury.tags,
            }
            for injury in injuries
        ]

    def _export_family_history(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export family history data (family members and their conditions)."""
        query = (
            self.db.query(FamilyMember)
            .options(joinedload(FamilyMember.family_conditions))
            .filter(FamilyMember.patient_id == patient.id)
            .order_by(FamilyMember.relationship, FamilyMember.name)
        )
        if start_date:
            query = query.filter(FamilyMember.created_at >= start_date)
        if end_date:
            query = query.filter(FamilyMember.created_at <= end_date)

        family_members = query.all()

        logger.info(
            f"Successfully exported family_history data for patient {patient.id}"
        )

        return [
            {
                "id": member.id,
                "name": member.name,
                "relationship": member.relationship,
                "gender": member.gender,
                "birth_year": member.birth_year,
                "death_year": member.death_year,
                "is_deceased": member.is_deceased,
                "notes": member.notes,
                "conditions": [
                    {
                        "id": condition.id,
                        "condition_name": condition.condition_name,
                        "diagnosis_age": condition.diagnosis_age,
                        "severity": condition.severity,
                        "status": condition.status,
                        "condition_type": condition.condition_type,
                        "icd10_code": condition.icd10_code,
                        "notes": condition.notes,
                    }
                    for condition in (member.family_conditions or [])
                ],
            }
            for member in family_members
        ]

    def _export_insurance(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export insurance data."""
        query = (
            self.db.query(Insurance)
            .filter(Insurance.patient_id == patient.id)
            .order_by(Insurance.is_primary.desc(), Insurance.insurance_type)
        )
        if start_date:
            query = query.filter(Insurance.effective_date >= start_date)
        if end_date:
            query = query.filter(Insurance.effective_date <= end_date)

        insurances = query.all()

        logger.info(f"Successfully exported insurance data for patient {patient.id}")

        return [
            {
                "id": insurance.id,
                "insurance_type": insurance.insurance_type,
                "company_name": insurance.company_name,
                "employer_group": insurance.employer_group,
                "member_name": insurance.member_name,
                "member_id": insurance.member_id,
                "group_number": insurance.group_number,
                "plan_name": insurance.plan_name,
                "policy_holder_name": insurance.policy_holder_name,
                "relationship_to_holder": insurance.relationship_to_holder,
                "effective_date": (
                    insurance.effective_date.isoformat()
                    if insurance.effective_date
                    else None
                ),
                "expiration_date": (
                    insurance.expiration_date.isoformat()
                    if insurance.expiration_date
                    else None
                ),
                "status": insurance.status,
                "is_primary": insurance.is_primary,
                "coverage_details": insurance.coverage_details,
                "contact_info": insurance.contact_info,
                "notes": insurance.notes,
            }
            for insurance in insurances
        ]

    def _export_medical_equipment(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export medical equipment data."""
        from app.models.procedures import MedicalEquipment

        query = (
            self.db.query(MedicalEquipment)
            .options(joinedload(MedicalEquipment.practitioner))
            .filter(MedicalEquipment.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, MedicalEquipment, start_date, end_date)
        equipment_list = query.all()
        return [
            {
                "id": equip.id,
                "equipment_name": equip.equipment_name,
                "equipment_type": equip.equipment_type,
                "manufacturer": equip.manufacturer,
                "model_number": equip.model_number,
                "serial_number": equip.serial_number,
                "status": equip.status,
                "prescribed_date": (
                    equip.prescribed_date.isoformat()
                    if equip.prescribed_date is not None
                    else None
                ),
                "last_service_date": (
                    equip.last_service_date.isoformat()
                    if equip.last_service_date is not None
                    else None
                ),
                "next_service_date": (
                    equip.next_service_date.isoformat()
                    if equip.next_service_date is not None
                    else None
                ),
                "supplier": equip.supplier,
                "usage_instructions": equip.usage_instructions,
                "prescribed_by": (
                    equip.practitioner.name if equip.practitioner else None
                ),
                "notes": equip.notes,
                "tags": equip.tags,
            }
            for equip in equipment_list
        ]

    def _export_blood_donations(
        self,
        patient: Patient,
        start_date: Optional[date],
        end_date: Optional[date],
        unit_system: str = "imperial",
        hemoglobin_unit: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Export blood donations, newest first, in the requested units."""
        query = self.db.query(BloodDonation).filter(
            BloodDonation.patient_id == patient.id
        )
        query = self._apply_date_filter(query, BloodDonation, start_date, end_date)
        donations = query.order_by(
            BloodDonation.donation_date.desc(), BloodDonation.id.desc()
        ).all()

        hemoglobin_unit = resolve_hemoglobin_unit(hemoglobin_unit)
        temperature_label = UnitConverter.get_unit_labels(unit_system)["temperature"]

        return [
            {
                "id": donation.id,
                "donation_date": donation.donation_date.isoformat(),
                "donation_type": donation.donation_type,
                "location": donation.location,
                "systolic_bp": donation.systolic_bp,
                "diastolic_bp": donation.diastolic_bp,
                "temperature": (
                    UnitConverter.fahrenheit_to_celsius(donation.temperature)
                    if unit_system == "metric"
                    else donation.temperature
                ),
                "temperature_unit": temperature_label,
                "hemoglobin": convert_hemoglobin_from_g_dl(
                    donation.hemoglobin, hemoglobin_unit
                ),
                "hemoglobin_unit": HEMOGLOBIN_UNIT_LABELS[hemoglobin_unit],
                "notes": donation.notes,
                "tags": donation.tags,
            }
            for donation in donations
        ]

    def _export_imaging_studies(
        self, patient: Patient, start_date: Optional[date], end_date: Optional[date]
    ) -> List[Dict[str, Any]]:
        """Export imaging study records (not their files), newest first, undated last."""
        query = (
            self.db.query(ImagingStudy)
            .options(
                joinedload(ImagingStudy.practitioner),
                selectinload(ImagingStudy.encounter_relationships).joinedload(
                    EncounterImagingStudy.encounter
                ),
                selectinload(ImagingStudy.procedure_relationships).joinedload(
                    ImagingStudyProcedure.procedure
                ),
                selectinload(ImagingStudy.condition_relationships).joinedload(
                    ImagingStudyCondition.condition
                ),
                selectinload(ImagingStudy.lab_result_relationships).joinedload(
                    ImagingStudyLabResult.lab_result
                ),
            )
            .filter(ImagingStudy.patient_id == patient.id)
        )
        query = self._apply_date_filter(query, ImagingStudy, start_date, end_date)
        studies = query.order_by(
            ImagingStudy.study_date.desc().nulls_last(), ImagingStudy.id.desc()
        ).all()

        return [
            {
                "id": study.id,
                "name": study.display_name,
                "description": study.study_description,
                "study_date": (
                    study.study_date.isoformat() if study.study_date else None
                ),
                "modalities": study.modalities or [],
                "body_part": study.body_part,
                "institution": study.institution_name,
                "referring_physician": study.referring_physician,
                "accession_number": study.accession_number,
                "practitioner": study.practitioner_name,
                "series": study.series_count,
                "images": study.instance_count,
                "report": study.report_text,
                "linked_visits": sorted(
                    f"{rel.encounter.reason} ({rel.encounter.date.isoformat()})"
                    for rel in study.encounter_relationships
                    if rel.encounter is not None
                ),
                "linked_procedures": sorted(
                    rel.procedure.procedure_name
                    for rel in study.procedure_relationships
                    if rel.procedure is not None
                ),
                "linked_conditions": sorted(
                    rel.condition.display_name
                    for rel in study.condition_relationships
                    if rel.condition is not None
                ),
                "linked_lab_results": sorted(
                    rel.lab_result.test_name
                    for rel in study.lab_result_relationships
                    if rel.lab_result is not None
                ),
                "notes": study.notes,
                "tags": study.tags,
                "study_instance_uid": study.study_instance_uid,
            }
            for study in studies
        ]

    async def get_export_summary(self, user_id: int) -> Dict[str, Any]:
        """Get summary of available data for export using active patient."""
        patient = get_active_patient_for_user(self.db, user_id)
        if not patient:
            raise ValueError("No active patient available")

        return await self.get_export_summary_by_patient_id(patient.id)

    async def get_export_summary_by_patient_id(self, patient_id: int) -> Dict[str, Any]:
        """Get summary of available data for export by patient ID (Phase 1 compatible)."""
        patient = self.db.query(Patient).filter(Patient.id == patient_id).first()
        if not patient:
            raise ValueError("Patient record not found")

        imaging_count, imaging_bytes = imaging_files_size(
            self._imaging_studies(patient.id)
        )
        return {
            "patient_id": patient.id,
            "imaging_files": {
                "studies": imaging_count,
                "total_bytes": imaging_bytes,
                "max_bytes": settings.IMAGING_EXPORT_MAX_SIZE,
            },
            "counts": {
                "medications": self.db.query(Medication)
                .filter(Medication.patient_id == patient.id)
                .count(),
                "lab_results": self.db.query(LabResult)
                .filter(LabResult.patient_id == patient.id)
                .count(),
                "allergies": self.db.query(Allergy)
                .filter(Allergy.patient_id == patient.id)
                .count(),
                "conditions": self.db.query(Condition)
                .filter(Condition.patient_id == patient.id)
                .count(),
                "immunizations": self.db.query(Immunization)
                .filter(Immunization.patient_id == patient.id)
                .count(),
                "procedures": self.db.query(Procedure)
                .filter(Procedure.patient_id == patient.id)
                .count(),
                "treatments": self.db.query(Treatment)
                .filter(Treatment.patient_id == patient.id)
                .count(),
                "encounters": self.db.query(Encounter)
                .filter(Encounter.patient_id == patient.id)
                .count(),
                "vitals": self.db.query(Vitals)
                .filter(Vitals.patient_id == patient.id)
                .count(),
                "emergency_contacts": self.db.query(EmergencyContact)
                .filter(EmergencyContact.patient_id == patient.id)
                .count(),
                "practitioners": len(self._get_related_practitioner_ids(patient)),
                "pharmacies": len(self._get_related_pharmacy_ids(patient)),
                "symptoms": self.db.query(Symptom)
                .filter(Symptom.patient_id == patient.id)
                .count(),
                "injuries": self.db.query(Injury)
                .filter(Injury.patient_id == patient.id)
                .count(),
                "family_history": self.db.query(FamilyMember)
                .filter(FamilyMember.patient_id == patient.id)
                .count(),
                "insurance": self.db.query(Insurance)
                .filter(Insurance.patient_id == patient.id)
                .count(),
                "medical_equipment": self._count_medical_equipment(patient.id),
                "blood_donations": self.db.query(BloodDonation)
                .filter(BloodDonation.patient_id == patient.id)
                .count(),
                "imaging_studies": self.db.query(ImagingStudy)
                .filter(ImagingStudy.patient_id == patient.id)
                .count(),
            },
        }

    def _count_medical_equipment(self, patient_id: int) -> int:
        """Count medical equipment records for a patient."""
        from app.models.procedures import MedicalEquipment

        return (
            self.db.query(MedicalEquipment)
            .filter(MedicalEquipment.patient_id == patient_id)
            .count()
        )

    def _get_related_practitioner_ids(self, patient: Patient) -> List[int]:
        """Get all practitioner IDs related to a patient."""
        practitioner_ids = set()

        # Primary care physician
        if patient.physician_id:
            practitioner_ids.add(patient.physician_id)

        # Practitioners from medications
        med_practitioners = (
            self.db.query(Medication.practitioner_id)
            .filter(
                Medication.patient_id == patient.id,
                Medication.practitioner_id.isnot(None),
            )
            .distinct()
        )
        for (practitioner_id,) in med_practitioners:
            practitioner_ids.add(practitioner_id)

        # Practitioners from encounters
        encounter_practitioners = (
            self.db.query(Encounter.practitioner_id)
            .filter(
                Encounter.patient_id == patient.id,
                Encounter.practitioner_id.isnot(None),
            )
            .distinct()
        )
        for (practitioner_id,) in encounter_practitioners:
            practitioner_ids.add(practitioner_id)

        # Practitioners from lab results
        lab_practitioners = (
            self.db.query(LabResult.practitioner_id)
            .filter(
                LabResult.patient_id == patient.id,
                LabResult.practitioner_id.isnot(None),
            )
            .distinct()
        )
        for (practitioner_id,) in lab_practitioners:
            practitioner_ids.add(practitioner_id)

        return list(practitioner_ids)

    def _get_related_pharmacy_ids(self, patient: Patient) -> List[int]:
        """Get all pharmacy IDs related to a patient."""
        pharmacy_ids = (
            self.db.query(Medication.pharmacy_id)
            .filter(
                Medication.patient_id == patient.id, Medication.pharmacy_id.isnot(None)
            )
            .distinct()
        )
        return [pid for (pid,) in pharmacy_ids]

    def convert_to_csv(self, export_data: Dict[str, Any], scope: str) -> str:
        """Convert export data to CSV format with translated headers."""
        output = io.StringIO()

        # Get translator from export metadata
        csv_metadata = export_data.get("export_metadata", {})
        t = get_translator(
            csv_metadata.get("language", "en"),
            csv_metadata.get("date_format", "mdy"),
        )

        # Add patient info header if available
        if "patient_info" in export_data:
            patient_info = export_data["patient_info"]
            height_unit = patient_info.get("height_unit", "inches")
            weight_unit = patient_info.get("weight_unit", "lbs")

            output.write(f"# {t.text('patient_information').upper()}\n")
            output.write(
                f"# {t.field('name')}: {patient_info.get('first_name', '')} {patient_info.get('last_name', '')}\n"
            )
            birth_date_str = (
                t.format_date(patient_info.get("birth_date"))
                if patient_info.get("birth_date")
                else ""
            )
            output.write(f"# {t.text('birth_date')}: {birth_date_str}\n")
            output.write(
                f"# {t.text('blood_type')}: {patient_info.get('blood_type', '')}\n"
            )
            if patient_info.get("height"):
                output.write(
                    f"# {t.field('height')}: {patient_info.get('height')} {height_unit}\n"
                )
            if patient_info.get("weight"):
                output.write(
                    f"# {t.field('weight')}: {patient_info.get('weight')} {weight_unit}\n"
                )
            output.write("\n")

        if scope == "all":
            # For "all" scope, create separate sections for each data type
            for data_type, records in export_data.items():
                if data_type in ["patient_info", "export_metadata"]:
                    continue
                if records and isinstance(records, list) and len(records) > 0:
                    output.write(f"# {t.category(data_type).upper()}\n")
                    self._write_csv_section(output, records, translator=t)
                    output.write("\n")
        else:
            # For specific scope, write the relevant data
            data_key = scope
            if data_key in export_data and export_data[data_key]:
                records = export_data[data_key]
                if isinstance(records, list) and len(records) > 0:
                    output.write(f"# {t.category(scope).upper()}\n")
                    self._write_csv_section(output, records, translator=t)
                else:
                    output.write(f"# {t.text('no_data')}\n")
            else:
                output.write(f"# {t.text('no_data')}\n")

        return output.getvalue()

    def _format_csv_value(self, field_name: str, value: Any) -> str:
        """Format a value for CSV output with human-readable formatting."""
        if value is None or value == "":
            return ""

        # Attached files: one path per line (type and size are in the JSON export)
        if field_name == "attached_files" and isinstance(value, list):
            return "\n".join(f["zip_path"] for f in value)

        # Format nested conditions (for family history)
        if field_name == "conditions" and isinstance(value, list):
            if not value:
                return "None recorded"
            condition_strs = []
            for cond in value:
                if isinstance(cond, dict):
                    name = cond.get("condition_name", "Unknown")
                    age = cond.get("diagnosis_age")
                    severity = cond.get("severity", "")
                    if age is not None:
                        if severity:
                            condition_strs.append(f"{name} (age {age}, {severity})")
                        else:
                            condition_strs.append(f"{name} (age {age})")
                    else:
                        if severity:
                            condition_strs.append(f"{name} ({severity})")
                        else:
                            condition_strs.append(name)
            return "; ".join(condition_strs)

        # Format nested occurrences (for symptoms)
        if field_name == "occurrences" and isinstance(value, list):
            if not value:
                return "None recorded"
            return f"{len(value)} occurrence(s) recorded"

        # Format dates (remove timestamps)
        if field_name in [
            "start_date",
            "end_date",
            "ordered_date",
            "completed_date",
            "date_administered",
            "onset_date",
            "recorded_date",
            "date",
            "created_at",
            "updated_at",
            "first_occurrence_date",
            "last_occurrence_date",
            "date_of_injury",
            "effective_date",
            "expiration_date",
            "resolved_date",
            "prescribed_date",
            "last_service_date",
            "next_service_date",
        ]:
            str_value = str(value)
            if "T" in str_value:
                return str_value.split("T")[0]
            if len(str_value) > 10 and ":" in str_value:
                return str_value.split(" ")[0]

        # Format boolean values
        if field_name in [
            "is_primary",
            "is_active",
            "is_primary_physician",
            "drive_through",
            "twenty_four_hour",
            "is_chronic",
            "is_deceased",
            "upcoming",
        ]:
            if isinstance(value, bool):
                return "Yes" if value else "No"
            if str(value).lower() in ["true", "false"]:
                return "Yes" if str(value).lower() == "true" else "No"

        # Format tags (list of strings)
        if field_name == "tags" and isinstance(value, list):
            if not value:
                return ""
            return ", ".join(str(t) for t in value)

        # Semicolons, since a name can itself contain a comma
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return "; ".join(value)

        # Format other lists/dicts as JSON
        if isinstance(value, (list, dict)):
            return json.dumps(value)

        return str(value)

    def _write_csv_section(
        self, output: io.StringIO, records: List[Dict[str, Any]], translator=None
    ):
        """Write a section of data to CSV with translated headers."""
        if not records:
            return

        # Get all possible fieldnames from all records to handle inconsistent data
        fieldnames = set()
        for record in records:
            fieldnames.update(record.keys())
        fieldnames = sorted(list(fieldnames))

        # Build translated header row
        if translator:
            translated_headers = {f: translator.field(f) for f in fieldnames}
        else:
            translated_headers = {f: f.replace("_", " ").title() for f in fieldnames}

        # Use translated names as CSV column headers
        writer = csv.DictWriter(
            output,
            fieldnames=[translated_headers[f] for f in fieldnames],
            extrasaction="ignore",
        )
        writer.writeheader()
        # Write each record, mapping raw field names to translated header names
        for record in records:
            clean_record = {}
            for field in fieldnames:
                value = record.get(field)
                cell = self._format_csv_value(field, value)
                if translator and field == "attached_files" and not value:
                    cell = translator.text("no_files_attached")
                clean_record[translated_headers[field]] = cell
            writer.writerow(clean_record)

    async def convert_to_pdf(
        self,
        export_data: Dict[str, Any],
        include_files: bool = False,  # pylint: disable=unused-argument
    ) -> bytes:
        """Convert export data to PDF format with translated labels."""
        try:
            logger.info(
                f"Starting PDF generation for data with keys: {list(export_data.keys())}"
            )

            # Get translator from export metadata
            metadata = export_data.get("export_metadata", {})
            t = get_translator(
                metadata.get("language", "en"),
                metadata.get("date_format", "mdy"),
            )

            buffer = io.BytesIO()
            doc = SimpleDocTemplate(
                buffer,
                pagesize=A4,
                rightMargin=72,
                leftMargin=72,
                topMargin=72,
                bottomMargin=18,
            )
            styles = getSampleStyleSheet()
            font_normal, font_bold = self._pdf_fonts(metadata.get("language", "en"))
            for base_style in styles.byName.values():
                if isinstance(base_style, ParagraphStyle):
                    base_style.fontName = (
                        font_bold if "Bold" in base_style.fontName else font_normal
                    )
            story = []

            # Title
            title_style = ParagraphStyle(
                "CustomTitle",
                parent=styles["Heading1"],
                fontSize=18,
                spaceAfter=30,
                alignment=1,  # Center alignment
            )
            story.append(Paragraph(t.text("report_summary"), title_style))
            story.append(Spacer(1, 12))

            # Patient Info
            if "patient_info" in export_data:
                story.append(
                    Paragraph(t.text("patient_information"), styles["Heading2"])
                )
                patient_info = export_data["patient_info"]

                # Create patient info table with safe data handling
                # Use unit labels from patient_info if available, otherwise default to imperial
                height_unit = patient_info.get("height_unit", "inches")
                weight_unit = patient_info.get("weight_unit", "lbs")

                patient_data = [
                    [
                        t.field("name"),
                        f"{patient_info.get('first_name', '')} {patient_info.get('last_name', '')}".strip(),
                    ],
                    [
                        t.text("birth_date"),
                        (
                            t.format_date(patient_info.get("birth_date"))
                            if patient_info.get("birth_date")
                            else t.text("not_recorded")
                        ),
                    ],
                    [
                        t.text("blood_type"),
                        str(patient_info.get("blood_type") or t.text("not_recorded")),
                    ],
                    [
                        t.field("height"),
                        (
                            f"{patient_info['height']} {height_unit}"
                            if patient_info.get("height")
                            else t.text("not_recorded")
                        ),
                    ],
                    [
                        t.field("weight"),
                        (
                            f"{patient_info['weight']} {weight_unit}"
                            if patient_info.get("weight")
                            else t.text("not_recorded")
                        ),
                    ],
                    [
                        t.text("gender"),
                        t.gender(patient_info.get("gender"))
                        or t.text("not_recorded"),
                    ],
                ]

                patient_table = Table(patient_data, colWidths=[2 * inch, 4 * inch])
                patient_table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (0, -1), colors.grey),
                            ("TEXTCOLOR", (0, 0), (0, -1), colors.whitesmoke),
                            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                            ("FONTNAME", (0, 0), (-1, -1), font_normal),
                            ("FONTSIZE", (0, 0), (-1, -1), 10),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                            ("BACKGROUND", (1, 0), (-1, -1), colors.beige),
                            ("GRID", (0, 0), (-1, -1), 1, colors.black),
                        ]
                    )
                )
                story.append(patient_table)
                story.append(Spacer(1, 20))

            # Add each data section
            for section_name, section_data in export_data.items():
                if (
                    section_name in ["patient_info", "export_metadata"]
                    or not section_data
                ):
                    continue

                # Add section heading with modern styling
                section_title = t.category(section_name)

                # Create a modern section header style
                section_header_style = ParagraphStyle(
                    "SectionHeader",
                    parent=styles["Heading2"],
                    fontSize=14,
                    fontName=font_bold,
                    textColor=colors.Color(0.2, 0.4, 0.6),  # Professional blue
                    spaceAfter=16,
                    spaceBefore=20,
                    borderWidth=0,
                    borderColor=colors.Color(0.3, 0.5, 0.7),
                    borderPadding=0,
                    leftIndent=0,
                    backColor=None,
                )
                story.append(Paragraph(section_title, section_header_style))

                if isinstance(section_data, list) and len(section_data) > 0:
                    # Use card-based format for better readability with long text fields
                    self._add_card_based_section(
                        story,
                        section_data,
                        section_name,
                        styles,
                        translator=t,
                        font_normal=font_normal,
                        font_bold=font_bold,
                    )

                else:
                    story.append(Paragraph(t.text("no_data"), styles["Normal"]))

                story.append(Spacer(1, 20))

            # Export metadata
            if "export_metadata" in export_data:
                gen_date = t.format_date(
                    metadata.get("generated_at"), include_time=True
                )
                story.append(
                    Paragraph(
                        f"{t.text('generated_on')}: {gen_date} | {t.text('confidential_notice')}",
                        styles["Normal"],
                    )
                )

                if metadata.get("date_range", {}).get("start") or metadata.get(
                    "date_range", {}
                ).get("end"):
                    date_range = metadata.get("date_range", {})
                    start_date_str = (
                        t.format_date(date_range.get("start"))
                        if date_range.get("start")
                        else t.text("not_recorded")
                    )
                    end_date_str = (
                        t.format_date(date_range.get("end"))
                        if date_range.get("end")
                        else t.text("not_recorded")
                    )
                    story.append(
                        Paragraph(
                            f"{t.field('start_date')}: {start_date_str} - {t.field('end_date')}: {end_date_str}",
                            styles["Normal"],
                        )
                    )

                if metadata.get("include_files"):
                    story.append(
                        Paragraph(
                            t.text(
                                "attachments_included"
                                if metadata.get("has_attachments")
                                else "no_files_attached"
                            ),
                            styles["Normal"],
                        )
                    )
                else:
                    story.append(
                        Paragraph(t.text("attachments_not_included"), styles["Normal"])
                    )

            # Build the PDF document
            doc.build(story)

            # Get the PDF bytes
            pdf_bytes = buffer.getvalue()
            buffer.close()

            logger.info(f"PDF generated successfully, size: {len(pdf_bytes)} bytes")
            return pdf_bytes

        except Exception as e:
            logger.error(f"PDF generation error: {str(e)}")
            # Create a simple error PDF
            error_buffer = io.BytesIO()
            error_doc = SimpleDocTemplate(error_buffer, pagesize=A4)
            error_story = [
                Paragraph("PDF Generation Error", getSampleStyleSheet()["Heading1"]),
                Spacer(1, 12),
                Paragraph(
                    f"An error occurred while generating the PDF: {str(e)}",
                    getSampleStyleSheet()["Normal"],
                ),
                Spacer(1, 12),
                Paragraph(
                    "Please try exporting in JSON or CSV format instead.",
                    getSampleStyleSheet()["Normal"],
                ),
            ]
            error_doc.build(error_story)
            error_pdf_bytes = error_buffer.getvalue()
            error_buffer.close()
            return error_pdf_bytes

    @staticmethod
    def _pdf_fonts(language: str) -> tuple:
        """Return (normal, bold) PDF font names; Helvetica unless the script needs another."""
        # Imported here: custom_report_pdf_generator imports this module (UnitConverter)
        from app.services.custom_report_pdf_generator import CustomReportPDFGenerator

        dedicated = CustomReportPDFGenerator()._dedicated_fonts(language)
        return dedicated or ("Helvetica", "Helvetica-Bold")

    def _add_card_based_section(
        self,
        story,
        section_data,
        section_name,
        styles,
        translator=None,
        font_normal="Helvetica",
        font_bold="Helvetica-Bold",
    ):
        """Add a section using card-based format instead of tables for better readability."""
        t = translator or get_translator()

        # Create styles for wrapping text in table cells
        cell_value_style = ParagraphStyle(
            "CellValue",
            parent=styles["Normal"],
            fontSize=9,
            leading=12,
            textColor=colors.Color(0.1, 0.1, 0.1),
        )
        cell_label_style = ParagraphStyle(
            "CellLabel",
            parent=styles["Normal"],
            fontSize=9,
            leading=12,
            fontName=font_bold,
            textColor=colors.white,
            alignment=2,  # Right align
        )

        # Use translator for field labels, with fallback to title-cased field name
        def get_field_label(field_name):
            return t.field(field_name)

        _date_fields = {
            "start_date",
            "end_date",
            "ordered_date",
            "completed_date",
            "date_administered",
            "onset_date",
            "recorded_date",
            "date",
            "created_at",
            "updated_at",
            "first_occurrence_date",
            "last_occurrence_date",
            "date_of_injury",
            "effective_date",
            "expiration_date",
            "resolved_date",
            "prescribed_date",
            "last_service_date",
            "next_service_date",
            "donation_date",
            "study_date",
        }

        def format_value(field_name, value, record):
            """Format field values for display; returns None when there is nothing to show."""
            if value is None or value == "":
                return None

            # Format dates using translator's date preference
            if field_name in _date_fields:
                return t.format_date(value)

            # Attached files: the path on one line, then the type and size on the next
            if field_name == "attached_files" and isinstance(value, list):
                if not value:
                    return t.text("no_files_attached")
                return "\n".join(
                    f"{f['zip_path']}\n"
                    f"{f['file_type']}, {format_file_size(f['file_size'])}"
                    for f in value
                )

            str_value = str(value)

            # Vitals carry their unit in a sibling field (e.g. weight_unit)
            if field_name in _VITAL_UNIT_FIELDS:
                unit = record.get(_VITAL_UNIT_FIELDS[field_name])
                return f"{str_value} {unit}" if unit else str_value

            # Only upcoming visits are flagged; "Upcoming: No" on every past visit is noise
            if field_name == "upcoming":
                return t.text("yes") if value is True else None

            # Format boolean values
            if field_name in [
                "is_primary",
                "is_active",
                "is_primary_physician",
                "drive_through",
                "twenty_four_hour",
                "is_chronic",
                "is_deceased",
            ]:
                if isinstance(value, bool):
                    return t.text("yes") if value else t.text("no")
                if str_value.lower() in ["true", "false"]:
                    return t.text("yes") if str_value.lower() == "true" else t.text("no")

            # Format rating
            if field_name == "rating" and value is not None:
                try:
                    rating_num = float(value)
                    return f"{rating_num:.1f}/5.0"
                except (ValueError, TypeError):
                    pass

            # Format tags
            if field_name == "tags" and isinstance(value, list):
                if not value:
                    return None
                return ", ".join(str(tag) for tag in value)

            # Format associated conditions (for medications)
            if field_name == "associated_conditions" and isinstance(value, list):
                if not value:
                    return t.text("none_listed")
                parts = []
                for cond in value:
                    if isinstance(cond, dict):
                        text = cond.get("condition_name") or t.text("unknown_condition")
                        if cond.get("relevance_note"):
                            text += f" ({cond['relevance_note']})"
                        parts.append(f"• {text}")
                return "\n".join(parts)

            # Format associated medications (for conditions)
            if field_name == "associated_medications" and isinstance(value, list):
                if not value:
                    return t.text("none_listed")
                parts = []
                for med in value:
                    if isinstance(med, dict):
                        text = med.get("medication_name") or t.text(
                            "unknown_medication"
                        )
                        if med.get("dosage"):
                            text += f" {med['dosage']}"
                        if med.get("relevance_note"):
                            text += f" ({med['relevance_note']})"
                        parts.append(f"• {text}")
                return "\n".join(parts)

            # Format associated visits (for conditions)
            if field_name == "associated_visits" and isinstance(value, list):
                if not value:
                    return t.text("none_listed")
                parts = []
                for visit in value:
                    if isinstance(visit, dict):
                        text = visit.get("reason") or ""
                        if visit.get("date"):
                            text += f", {t.format_date(visit['date'])}"
                        if visit.get("relevance_note"):
                            text += f" ({visit['relevance_note']})"
                        parts.append(f"• {text}")
                return "\n".join(parts)

            # Format nested conditions (for family history)
            if field_name == "conditions" and isinstance(value, list):
                if not value:
                    return t.text("none_recorded")
                condition_strs = []
                for cond in value:
                    if isinstance(cond, dict):
                        name = cond.get("condition_name") or t.text(
                            "unknown_condition"
                        )
                        age = cond.get("diagnosis_age")
                        severity = t.value(cond.get("severity"))
                        if age is not None:
                            age_text = t.text("age_value", age=age)
                            condition_strs.append(
                                f"• {name} ({age_text}, {severity})"
                                if severity
                                else f"• {name} ({age_text})"
                            )
                        else:
                            condition_strs.append(
                                f"• {name} ({severity})" if severity else f"• {name}"
                            )
                return "\n".join(condition_strs)

            # Format nested occurrences (for symptoms)
            if field_name == "occurrences" and isinstance(value, list):
                if not value:
                    return t.text("none_recorded")
                return t.text("occurrences_recorded", count=len(value))

            # Format insurance coverage / contact detail dicts
            if field_name in ("coverage_details", "contact_info"):
                if isinstance(value, dict):
                    return "\n".join(
                        f"{t.insurance_detail(key)}: "
                        f"{t.value(detail) if key in _INSURANCE_CHOICE_DETAIL_KEYS else detail}"
                        for key, detail in value.items()
                        if detail not in (None, "")
                    ) or None

            # Semicolons, since a name can itself contain a comma
            if isinstance(value, list) and all(isinstance(v, str) for v in value):
                return "; ".join(value) or None

            if field_name == "relationship" and section_name in _RELATIONSHIP_SECTIONS:
                return t.relationship(str_value)

            if field_name == "gender" and section_name in _GENDER_SECTIONS:
                return t.gender(str_value)

            # Translate stored choice values; free text is returned unchanged
            if field_name in _CHOICE_FIELDS_BY_SECTION.get(section_name, ()):
                if field_name == "relationship_to_holder":
                    return t.relationship(str_value)
                return t.value(str_value)

            return str_value

        markdown_fields = MARKDOWN_FIELDS_BY_SECTION.get(section_name, frozenset())

        # Limit records per section
        for i, record in enumerate(section_data[:MAX_PDF_RECORDS_PER_SECTION]):
            if i > 0:
                story.append(Spacer(1, 12))  # Space between cards

            # Create card data - organize fields in a logical order
            card_data = []

            # Define field order for different record types
            if section_name == "medications":
                field_order = [
                    "medication_name",
                    "alternative_name",
                    "medication_type",
                    "dosage",
                    "frequency",
                    "route",
                    "indication",
                    "start_date",
                    "end_date",
                    "status",
                    "prescribed_by",
                    "pharmacy",
                    "side_effects",
                    "associated_conditions",
                    "notes",
                    "tags",
                ]
            elif section_name == "lab_results":
                field_order = [
                    "test_name",
                    "test_code",
                    "test_category",
                    "test_type",
                    "facility",
                    "labs_result",
                    "ordered_date",
                    "completed_date",
                    "ordered_by",
                    "status",
                    "attached_files",
                    "notes",
                    "tags",
                ]
            elif section_name == "allergies":
                field_order = [
                    "allergen",
                    "reaction",
                    "severity",
                    "onset_date",
                    "status",
                    "notes",
                    "tags",
                ]
            elif section_name == "conditions":
                field_order = [
                    "condition_name",
                    "diagnosis",
                    "onset_date",
                    "end_date",
                    "status",
                    "severity",
                    "icd10_code",
                    "snomed_code",
                    "code_description",
                    "diagnosed_by",
                    "associated_medications",
                    "associated_visits",
                    "notes",
                    "tags",
                ]
            elif section_name == "vitals":
                field_order = [
                    "recorded_date",
                    "systolic_bp",
                    "diastolic_bp",
                    "heart_rate",
                    "temperature",
                    "weight",
                    "height",
                    "oxygen_saturation",
                    "respiratory_rate",
                    "blood_glucose",
                    "a1c",
                    "glucose_context",
                    "bmi",
                    "pain_scale",
                    "device_used",
                    "import_source",
                    "location",
                    "recorded_by",
                    "notes",
                ]
            elif section_name == "symptoms":
                field_order = [
                    "symptom_name",
                    "category",
                    "status",
                    "is_chronic",
                    "first_occurrence_date",
                    "last_occurrence_date",
                    "occurrence_count",
                    "typical_triggers",
                    "general_notes",
                    "tags",
                ]
            elif section_name == "injuries":
                field_order = [
                    "injury_name",
                    "injury_type",
                    "body_part",
                    "laterality",
                    "date_of_injury",
                    "mechanism",
                    "severity",
                    "status",
                    "treatment_received",
                    "recovery_notes",
                    "practitioner",
                    "notes",
                    "tags",
                ]
            elif section_name == "family_history":
                field_order = [
                    "name",
                    "relationship",
                    "gender",
                    "birth_year",
                    "death_year",
                    "is_deceased",
                    "conditions",
                    "notes",
                ]
            elif section_name == "insurance":
                field_order = [
                    "insurance_type",
                    "company_name",
                    "plan_name",
                    "member_name",
                    "member_id",
                    "group_number",
                    "policy_holder_name",
                    "relationship_to_holder",
                    "effective_date",
                    "expiration_date",
                    "status",
                    "is_primary",
                    "employer_group",
                    "coverage_details",
                    "contact_info",
                    "notes",
                ]
            elif section_name == "immunizations":
                field_order = [
                    "vaccine_name",
                    "vaccine_trade_name",
                    "date_administered",
                    "dose_number",
                    "ndc_number",
                    "lot_number",
                    "manufacturer",
                    "site",
                    "route",
                    "expiration_date",
                    "location",
                    "administered_by",
                    "notes",
                    "tags",
                ]
            elif section_name == "procedures":
                field_order = [
                    "procedure_name",
                    "procedure_type",
                    "code",
                    "date",
                    "status",
                    "outcome",
                    "facility",
                    "procedure_setting",
                    "procedure_duration",
                    "procedure_complications",
                    "anesthesia_type",
                    "anesthesia_notes",
                    "performed_by",
                    "description",
                    "notes",
                    "tags",
                ]
            elif section_name == "treatments":
                field_order = [
                    "treatment_name",
                    "treatment_type",
                    "treatment_category",
                    "start_date",
                    "end_date",
                    "status",
                    "frequency",
                    "dosage",
                    "mode",
                    "outcome",
                    "location",
                    "prescribed_by",
                    "description",
                    "notes",
                    "tags",
                ]
            elif section_name == "encounters":
                field_order = [
                    "date",
                    "time",
                    "upcoming",
                    "reason",
                    "visit_type",
                    "chief_complaint",
                    "diagnosis",
                    "treatment_plan",
                    "follow_up_instructions",
                    "duration_minutes",
                    "location",
                    "priority",
                    "practitioner",
                    "associated_conditions",
                    "notes",
                    "tags",
                ]
            elif section_name == "medical_equipment":
                field_order = [
                    "equipment_name",
                    "equipment_type",
                    "manufacturer",
                    "model_number",
                    "serial_number",
                    "status",
                    "prescribed_date",
                    "last_service_date",
                    "next_service_date",
                    "supplier",
                    "usage_instructions",
                    "prescribed_by",
                    "notes",
                    "tags",
                ]
            elif section_name == "imaging_studies":
                field_order = [
                    "name",
                    "description",
                    "study_date",
                    "modalities",
                    "body_part",
                    "institution",
                    "referring_physician",
                    "accession_number",
                    "practitioner",
                    "series",
                    "images",
                    "linked_visits",
                    "linked_procedures",
                    "linked_conditions",
                    "linked_lab_results",
                    "report",
                    "notes",
                    "tags",
                ]
            elif section_name == "blood_donations":
                field_order = [
                    "donation_date",
                    "donation_type",
                    "location",
                    "systolic_bp",
                    "diastolic_bp",
                    "temperature",
                    "hemoglobin",
                    "notes",
                    "tags",
                ]
            elif section_name == "practitioners":
                field_order = [
                    "name",
                    "specialty",
                    "practice",
                    "phone_number",
                    "website",
                    "rating",
                    "is_primary_physician",
                ]
            elif section_name == "pharmacies":
                field_order = [
                    "name",
                    "brand",
                    "street_address",
                    "city",
                    "state",
                    "zip_code",
                    "country",
                    "store_number",
                    "phone_number",
                    "fax_number",
                    "email",
                    "website",
                    "hours",
                    "drive_through",
                    "twenty_four_hour",
                    "specialty_services",
                    "created_at",
                    "updated_at",
                ]
            elif section_name == "emergency_contacts":
                field_order = [
                    "name",
                    "relationship",
                    "phone_number",
                    "secondary_phone",
                    "email",
                    "is_primary",
                    "is_active",
                    "address",
                    "notes",
                    "created_at",
                    "updated_at",
                ]
            else:
                # Unknown section - show every field except internal identifiers
                field_order = [
                    key
                    for key in record.keys()
                    if key != "id" and not key.endswith("_id")
                ]

            # Sections without a dedicated slot show attachments last
            if "attached_files" in record and "attached_files" not in field_order:
                field_order = [*field_order, "attached_files"]

            # Add fields to card in order
            for field_name in field_order:
                if field_name in record:
                    display_name = get_field_label(field_name)
                    formatted_value = format_value(field_name, record[field_name], record)

                    if formatted_value is not None:  # Only show fields with values
                        if field_name in markdown_fields:
                            value_markup = notes_to_reportlab_markup(formatted_value)
                        # Use Paragraph for values that need text wrapping
                        # Convert newlines to <br/> tags for proper PDF rendering
                        elif "\n" in formatted_value or len(formatted_value) > 50:
                            # Escape any HTML-like characters and convert newlines
                            value_markup = (
                                formatted_value.replace("&", "&amp;")
                                .replace("<", "&lt;")
                                .replace(">", "&gt;")
                                .replace("\n", "<br/>")
                            )
                        else:
                            card_data.append([f"{display_name}:", formatted_value])
                            continue
                        card_data.append(
                            [
                                Paragraph(f"{display_name}:", cell_label_style),
                                Paragraph(value_markup, cell_value_style),
                            ]
                        )

            # Create the card as a table with label-value pairs
            if card_data:
                # splitInRow lets a row taller than a page (many attachments) split
                card_table = Table(
                    card_data, colWidths=[2.2 * inch, 4.3 * inch], splitInRow=1
                )

                # Define modern medical color scheme
                label_bg_color = colors.Color(0.2, 0.4, 0.6)  # Professional blue
                value_bg_color = colors.Color(0.95, 0.97, 1.0)  # Very light blue
                border_color = colors.Color(0.3, 0.5, 0.7)  # Darker blue for borders
                text_color = colors.white  # White text on blue background
                value_text_color = colors.Color(0.1, 0.1, 0.1)  # Dark gray for values

                card_table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (0, -1), label_bg_color),
                            ("BACKGROUND", (1, 0), (1, -1), value_bg_color),
                            ("TEXTCOLOR", (0, 0), (0, -1), text_color),
                            ("TEXTCOLOR", (1, 0), (1, -1), value_text_color),
                            ("FONTNAME", (0, 0), (0, -1), font_bold),
                            ("FONTNAME", (1, 0), (1, -1), font_normal),
                            ("FONTSIZE", (0, 0), (-1, -1), 9),
                            ("ALIGN", (0, 0), (0, -1), "RIGHT"),
                            ("ALIGN", (1, 0), (1, -1), "LEFT"),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 8),
                            ("LEFTPADDING", (0, 0), (0, -1), 12),
                            ("RIGHTPADDING", (0, 0), (0, -1), 8),
                            ("LEFTPADDING", (1, 0), (1, -1), 12),
                            ("RIGHTPADDING", (1, 0), (1, -1), 8),
                            ("GRID", (0, 0), (-1, -1), 1.5, border_color),
                            (
                                "LINEBELOW",
                                (0, -1),
                                (-1, -1),
                                3,
                                border_color,
                            ),  # Thicker bottom border
                            (
                                "LINEBEFORE",
                                (0, 0),
                                (0, -1),
                                3,
                                border_color,
                            ),  # Thicker left border
                            (
                                "LINEAFTER",
                                (-1, 0),
                                (-1, -1),
                                3,
                                border_color,
                            ),  # Thicker right border
                            (
                                "LINEABOVE",
                                (0, 0),
                                (-1, 0),
                                3,
                                border_color,
                            ),  # Thicker top border
                        ]
                    )
                )
                story.append(card_table)

        # Add note if data was truncated
        if len(section_data) > MAX_PDF_RECORDS_PER_SECTION:
            story.append(Spacer(1, 12))
            story.append(
                Paragraph(
                    t.text(
                        "records_truncated",
                        shown=MAX_PDF_RECORDS_PER_SECTION,
                        total=len(section_data),
                    ),
                    styles["Italic"],
                )
            )
