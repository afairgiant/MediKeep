"""Stored references that cross patients are removed, kept, and restorable."""

# pylint: disable=redefined-outer-name

from datetime import date

import pytest
from sqlalchemy import MetaData, Table, create_engine, delete, inspect, text
from sqlalchemy.orm import Session

from app.models.models import (
    Base,
    Condition,
    Encounter,
    MedicalSpecialty,
    Medication,
    Patient,
    Pharmacy,
    Practitioner,
    Symptom,
    SymptomCondition,
    Treatment,
    TreatmentMedication,
    User,
)
from tests.utils.migrations import run_migration

MIGRATION = "20261207_0928_7631e9778fb7_remove_cross_patient_record_references.py"
BACKUP_TABLE = "removed_record_references"


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    # The schema as this migration found it: a visit still had a condition_id
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE encounters ADD COLUMN condition_id INTEGER "
            "REFERENCES conditions (id)"
        )
    yield engine
    engine.dispose()


def _seed(session):
    """For one patient, a visit and a symptom link that are right and one of each
    that name another patient's condition."""
    user = User(
        username="u",
        email="u@example.com",
        password_hash="x",
        full_name="U",
        role="user",
    )
    session.add(user)
    session.flush()
    first, second = (
        Patient(
            user_id=user.id,
            owner_user_id=user.id,
            first_name=name,
            last_name="Patient",
            birth_date=date(1990, 1, 1),
        )
        for name in ("First", "Second")
    )
    session.add_all([first, second])
    session.flush()
    own, other = (
        Condition(patient_id=p.id, diagnosis="Asthma", status="active")
        for p in (first, second)
    )
    symptom = Symptom(
        patient_id=first.id,
        symptom_name="Cough",
        first_occurrence_date=date(2025, 1, 10),
    )
    session.add_all([own, other, symptom])
    session.flush()
    # The last visit has no patient, so no condition is its own patient's
    named = ((first.id, own), (first.id, other), (None, other))
    visits = [
        Encounter(patient_id=patient_id, reason="Checkup", date=date(2025, 1, 10))
        for patient_id, _ in named
    ]
    session.add_all(visits)
    session.flush()
    for visit, (_, condition) in zip(visits, named):
        session.execute(
            text("UPDATE encounters SET condition_id = :condition WHERE id = :id"),
            {"condition": condition.id, "id": visit.id},
        )
    links = [
        SymptomCondition(
            symptom_id=symptom.id, condition_id=condition.id, relevance_note="note"
        )
        for condition in (own, other)
    ]
    session.add_all(links)
    session.commit()
    return own.id, other.id, [v.id for v in visits]


def _state(engine, visit_ids):
    with Session(engine) as session:
        return (
            [
                session.execute(
                    text("SELECT condition_id FROM encounters WHERE id = :id"),
                    {"id": i},
                ).scalar_one()
                for i in visit_ids
            ],
            sorted(
                (row.condition_id, row.relevance_note, row.created_at is not None)
                for row in session.query(SymptomCondition)
            ),
        )


def test_upgrade_removes_only_what_crosses_patients_and_downgrade_restores_it(engine):
    with Session(engine) as session:
        own, other, visit_ids = _seed(session)
    before = _state(engine, visit_ids)

    run_migration(engine, MIGRATION, "upgrade")

    assert _state(engine, visit_ids) == ([own, None, None], [(own, "note", True)])
    with engine.connect() as conn:
        table = Table(BACKUP_TABLE, MetaData(), autoload_with=conn)
        kept = conn.execute(table.select()).mappings().all()
    assert sorted(row["table_name"] for row in kept) == [
        "encounters",
        "encounters",
        "symptom_conditions",
    ]

    run_migration(engine, MIGRATION, "downgrade")

    assert _state(engine, visit_ids) == before
    assert before[0] == [own, other, other]
    assert BACKUP_TABLE not in inspect(engine).get_table_names()


def test_downgrade_clears_an_optional_record_deleted_since_the_upgrade(engine):
    with Session(engine) as session:
        _seed(session)
        first, second = session.query(Patient).order_by(Patient.id).all()
        treatment = Treatment(patient_id=first.id, treatment_name="Inhaler")
        medication = Medication(patient_id=second.id, medication_name="Salbutamol")
        specialty = MedicalSpecialty(name="General")
        prescriber = Practitioner(name="Dr. Example", specialty_rel=specialty)
        pharmacy = Pharmacy(name="Corner Pharmacy")
        session.add_all([treatment, medication, prescriber, pharmacy])
        session.flush()
        session.add(
            TreatmentMedication(
                treatment_id=treatment.id,
                medication_id=medication.id,
                specific_prescriber_id=prescriber.id,
                specific_pharmacy_id=pharmacy.id,
            )
        )
        session.commit()
        prescriber_id, pharmacy_id = prescriber.id, pharmacy.id

    run_migration(engine, MIGRATION, "upgrade")
    with engine.begin() as conn:
        conn.execute(delete(Pharmacy).where(Pharmacy.id == pharmacy_id))
    run_migration(engine, MIGRATION, "downgrade")

    with Session(engine) as session:
        link = session.query(TreatmentMedication).one()
        assert link.specific_pharmacy_id is None
        assert link.specific_prescriber_id == prescriber_id
