"""The order the web app's writes lock rows in (app.core.database.row_locks)."""

from datetime import date

from app.crud.condition import condition as condition_crud
from app.crud.encounter import encounter_condition
from app.crud.patient import patient as patient_crud
from app.models.associations import EncounterCondition
from app.models.models import (
    Allergy,
    Condition,
    Encounter,
    Medication,
    Procedure,
    Treatment,
)
from app.services.tag_service import tag_service
from app.services.user_deletion_service import UserDeletionService
from tests.row_lock_recorder import recorded_locks


def _condition(db, patient, name):
    row = Condition(patient_id=patient.id, diagnosis=name, status="active")
    db.add(row)
    db.commit()
    return row


def _visit(db, patient):
    row = Encounter(patient_id=patient.id, reason="Checkup", date=date(2026, 1, 1))
    db.add(row)
    db.commit()
    return row


def test_a_delete_locks_what_it_touches_before_the_record(db_session, test_patient):
    record = _condition(db_session, test_patient, "Asthma")

    with recorded_locks() as locked:
        condition_crud.delete(db_session, id=record.id)

    patient, *touched, itself = locked
    assert (patient, itself) == ("patients", "conditions")
    assert touched == sorted(touched)
    assert {"encounter_conditions", "treatments", "procedures"} <= set(touched)


def test_bulk_links_are_inserted_in_id_order_and_returned_as_asked(
    db_session, test_patient
):
    visit = _visit(db_session, test_patient)
    first = _condition(db_session, test_patient, "Asthma")
    second = _condition(db_session, test_patient, "Migraine")

    created = encounter_condition.create_bulk(
        db_session, encounter_id=visit.id, entity_ids=[second.id, first.id]
    )

    assert [link.condition_id for link in created] == [second.id, first.id]
    stored = db_session.query(EncounterCondition).order_by(EncounterCondition.id)
    assert [link.condition_id for link in stored] == [first.id, second.id]


def test_a_patient_delete_locks_the_patient_first(db_session, test_patient):
    with recorded_locks() as locked:
        patient_crud.delete(db_session, id=test_patient.id)

    assert locked[0] == "patients"


def test_a_tag_rename_locks_in_the_order_deletes_do(
    db_session, test_user, test_patient
):
    owner = {"patient_id": test_patient.id, "tags": ["old"]}
    db_session.add_all(
        [
            Condition(diagnosis="Asthma", status="active", **owner),
            Medication(medication_name="Inhaler", status="active", **owner),
            Treatment(treatment_name="Therapy", status="active", **owner),
            Procedure(
                procedure_name="Test",
                date=date(2026, 1, 1),
                status="completed",
                **owner
            ),
            Allergy(allergen="Latex", reaction="Rash", severity="mild", **owner),
        ]
    )
    db_session.commit()

    with recorded_locks() as locked:
        tag_service.rename_tag_across_entities(
            db_session, old_tag="old", new_tag="new", user_id=test_user.id
        )

    assert locked[0] == "patients"
    position = locked.index
    assert position("procedures") < position("treatments") < position("conditions")
    assert position("allergies") < position("medications")


def test_a_user_delete_locks_their_patients_before_the_account(
    db_session, test_user, test_patient, test_admin_user
):
    with recorded_locks() as locked:
        UserDeletionService().delete_user_account(db_session, test_user.id)

    assert locked.index("patients") < locked.index("users")
