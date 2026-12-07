"""Stored references that cross patients are removed, kept, and restorable."""

# pylint: disable=redefined-outer-name

from datetime import date

import pytest
from sqlalchemy import MetaData, Table, create_engine, inspect
from sqlalchemy.orm import Session

from app.models.models import (
    Base,
    Condition,
    Encounter,
    Patient,
    Symptom,
    SymptomCondition,
    User,
)
from tests.utils.migrations import run_migration

MIGRATION = "20261207_0928_7631e9778fb7_remove_cross_patient_record_references.py"
BACKUP_TABLE = "removed_record_references"


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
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
    visits = [
        Encounter(
            patient_id=first.id,
            reason="Checkup",
            date=date(2025, 1, 10),
            condition_id=condition.id,
        )
        for condition in (own, other)
    ]
    links = [
        SymptomCondition(
            symptom_id=symptom.id, condition_id=condition.id, relevance_note="note"
        )
        for condition in (own, other)
    ]
    session.add_all(visits + links)
    session.commit()
    return own.id, other.id, [v.id for v in visits]


def _state(engine, visit_ids):
    with Session(engine) as session:
        return (
            [session.get(Encounter, i).condition_id for i in visit_ids],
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

    assert _state(engine, visit_ids) == ([own, None], [(own, "note", True)])
    with engine.connect() as conn:
        table = Table(BACKUP_TABLE, MetaData(), autoload_with=conn)
        kept = conn.execute(table.select()).mappings().all()
    assert sorted(row["table_name"] for row in kept) == [
        "encounters",
        "symptom_conditions",
    ]

    run_migration(engine, MIGRATION, "downgrade")

    assert _state(engine, visit_ids) == before
    assert before[0] == [own, other]
    assert BACKUP_TABLE not in inspect(engine).get_table_names()
