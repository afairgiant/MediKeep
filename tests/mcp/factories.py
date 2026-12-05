"""Realistic records for the read-tool tests, built from the real models.

One record of every kind an agent can read, with the values a person would enter.
Fixtures use these so a test fails when the registry names a column that is not there
or an output leaks a field it should not.
"""

from datetime import date, datetime

from sqlalchemy.orm import Session

from app.models.clinical import (
    Allergy,
    BloodDonation,
    Condition,
    Encounter,
    Immunization,
    Medication,
    Symptom,
    SymptomOccurrence,
    Vitals,
)
from app.models.family import FamilyCondition, FamilyMember
from app.models.files import EntityFile
from app.models.imaging import ImagingStudy
from app.models.injuries import Injury, InjuryType
from app.models.labs import LabResult, LabTestComponent
from app.models.models import Patient
from app.models.patient import EmergencyContact, Insurance
from app.models.practice import MedicalSpecialty, Pharmacy, Practice, Practitioner
from app.models.procedures import MedicalEquipment, Procedure, Treatment
from app.mcp.scopes import CATEGORIES

READ_EVERYTHING = {category: "read" for category in CATEGORIES}


def make_directory(db: Session) -> dict:
    """A practitioner (with specialty and practice), a pharmacy and a practice."""
    specialty = MedicalSpecialty(name="Cardiology", is_active=True)
    practice = Practice(name="Heart Clinic", phone_number="555-0100")
    db.add_all([specialty, practice])
    db.flush()
    practitioner = Practitioner(
        name="Dr. Ada Lovelace",
        specialty_id=specialty.id,
        practice="Heart Clinic",
        practice_id=practice.id,
        phone_number="555-0101",
        email="ada@example.com",
        rating=4.5,
    )
    pharmacy = Pharmacy(name="Corner Pharmacy", city="Springfield", state="IL")
    db.add_all([practitioner, pharmacy])
    db.commit()
    return {
        "practitioners": practitioner,
        "pharmacies": pharmacy,
        "practices": practice,
    }


def make_records(db: Session, patient: Patient, directory: dict) -> dict:
    """One record of every patient-scoped kind for patient, plus files on two of them.

    Returns {kind: record}; the documents are under "documents" (the lab result's file)
    and "documents_medication".
    """
    doctor = directory["practitioners"]
    pharmacy = directory["pharmacies"]
    pid = patient.id

    condition = Condition(
        patient_id=pid,
        practitioner_id=doctor.id,
        condition_name="Hypertension",
        diagnosis="Essential hypertension",
        status="active",
        severity="moderate",
        onset_date=date(2021, 3, 14),
        icd10_code="I10",
        notes="Monitor at home",
        tags=["chronic"],
    )
    medication = Medication(
        patient_id=pid,
        practitioner_id=doctor.id,
        pharmacy_id=pharmacy.id,
        medication_name="Lisinopril",
        medication_type="prescription",
        dosage="10 mg",
        frequency="daily",
        status="active",
        effective_period_start=date(2021, 4, 1),
        notes="Take in the morning",
        reminder_enabled=False,
        tags=["bp"],
    )
    db.add_all([condition, medication])
    db.flush()

    injury_type = db.query(InjuryType).filter(InjuryType.name == "Fracture").first()
    if injury_type is None:
        injury_type = InjuryType(name="Fracture", is_system=True)
        db.add(injury_type)
        db.flush()

    lab = LabResult(
        patient_id=pid,
        practitioner_id=doctor.id,
        test_name="Lipid panel",
        status="completed",
        is_panel=True,
        completed_date=date(2024, 5, 2),
        facility="City Lab",
        notes="Fasting",
    )
    symptom = Symptom(
        patient_id=pid,
        symptom_name="Headache",
        status="active",
        is_chronic=False,
        first_occurrence_date=date(2024, 6, 1),
        general_notes="Mostly evenings",
    )
    family_member = FamilyMember(
        patient_id=pid, name="Grace", relationship="mother", is_deceased=False
    )
    records = {
        "allergies": Allergy(
            patient_id=pid,
            medication_id=medication.id,
            allergen="Penicillin",
            reaction="Rash",
            severity="moderate",
            status="active",
            onset_date=date(2010, 1, 5),
        ),
        "conditions": condition,
        "medications": medication,
        "lab_results": lab,
        "immunizations": Immunization(
            patient_id=pid,
            practitioner_id=doctor.id,
            vaccine_name="Influenza",
            date_administered=date(2024, 10, 1),
            lot_number="LOT123",
        ),
        "procedures": Procedure(
            patient_id=pid,
            practitioner_id=doctor.id,
            condition_id=condition.id,
            procedure_name="Colonoscopy",
            date=date(2023, 2, 20),
            status="completed",
        ),
        "injuries": Injury(
            patient_id=pid,
            practitioner_id=doctor.id,
            injury_type_id=injury_type.id,
            injury_name="Broken wrist",
            body_part="wrist",
            laterality="left",
            date_of_injury=date(2022, 8, 9),
            status="healed",
        ),
        "symptoms": symptom,
        "vitals": Vitals(
            patient_id=pid,
            practitioner_id=doctor.id,
            recorded_date=datetime(2024, 7, 4, 9, 30),
            systolic_bp=128,
            diastolic_bp=82,
            heart_rate=68,
            weight=172.5,
            temperature=98.4,
            import_source="device-sync",
        ),
        "encounters": Encounter(
            patient_id=pid,
            practitioner_id=doctor.id,
            condition_id=condition.id,
            reason="Annual physical",
            date=date(2024, 9, 12),
            visit_type="routine",
            reminder_enabled=False,
            reminder_include_details=False,
        ),
        "treatments": Treatment(
            patient_id=pid,
            practitioner_id=doctor.id,
            condition_id=condition.id,
            treatment_name="Physical therapy",
            mode="outpatient",
            start_date=date(2022, 9, 1),
            status="completed",
        ),
        "medical_equipment": MedicalEquipment(
            patient_id=pid,
            equipment_name="Blood pressure monitor",
            equipment_type="monitor",
            status="active",
            serial_number="SN-0042",
            prescribed_date=date(2021, 5, 1),
        ),
        "insurance": Insurance(
            patient_id=pid,
            insurance_type="medical",
            company_name="Acme Health",
            member_name="Test User",
            member_id="MEMBER-7788",
            group_number="GRP-55",
            effective_date=date(2024, 1, 1),
            status="active",
            is_primary=True,
        ),
        "emergency_contacts": EmergencyContact(
            patient_id=pid,
            name="Sam Contact",
            relationship="spouse",
            phone_number="555-0199",
            is_primary=True,
            is_active=True,
        ),
        "family_history": family_member,
        "imaging_studies": ImagingStudy(
            patient_id=pid,
            practitioner_id=doctor.id,
            study_instance_uid="1.2.840.99999",
            study_date=date(2024, 3, 3),
            modalities=["CT"],
            body_part="chest",
            title="Chest CT",
            report_text="No acute findings.",
            series_count=2,
            instance_count=120,
            total_size=1024,
        ),
        "blood_donations": BloodDonation(
            patient_id=pid,
            donation_date=date(2024, 4, 4),
            donation_type="whole blood",
            hemoglobin=14.1,
        ),
    }
    db.add_all(records.values())
    db.flush()

    db.add_all(
        [
            LabTestComponent(
                lab_result_id=lab.id,
                test_name="LDL cholesterol",
                value=110.0,
                unit="mg/dL",
                display_order=1,
            ),
            SymptomOccurrence(
                symptom_id=symptom.id,
                occurrence_date=date(2024, 6, 2),
                severity="mild",
                notes="After work",
            ),
            FamilyCondition(
                family_member_id=family_member.id,
                condition_name="Type 2 diabetes",
                diagnosis_age=55,
            ),
        ]
    )
    lab_file = EntityFile(
        entity_type="lab-result",
        entity_id=lab.id,
        file_name="lipids.pdf",
        file_path="/secret/uploads/lipids.pdf",
        file_type="application/pdf",
        file_size=2048,
        description="Lab report",
        uploaded_at=datetime(2024, 5, 3, 12, 0),
        storage_backend="local",
        sync_status="synced",
        paperless_document_id="777",
        uploaded_by_user_id=patient.owner_user_id,
    )
    medication_file = EntityFile(
        entity_type="medication",
        entity_id=medication.id,
        file_name="label.png",
        file_path="/secret/uploads/label.png",
        file_type="image/png",
        file_size=512,
        uploaded_at=datetime(2024, 5, 4, 12, 0),
        storage_backend="local",
        sync_status="synced",
    )
    db.add_all([lab_file, medication_file])
    db.commit()
    return {**records, "documents": lab_file, "documents_medication": medication_file}
