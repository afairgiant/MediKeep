"""Rules the web API and MCP share for a treatment's links."""

import pytest
from pydantic import ValidationError

from app.schemas.treatment import (
    MAX_VISIT_SEQUENCE,
    LabResultTreatmentCreate,
    TreatmentEncounterCreate,
    TreatmentEncounterUpdate,
    TreatmentEquipmentUpdate,
    TreatmentLabResultUpdate,
    TreatmentMedicationCreate,
)


@pytest.mark.parametrize(
    "schema,ids",
    [(TreatmentEncounterCreate, {"encounter_id": 1}), (TreatmentEncounterUpdate, {})],
)
def test_a_visit_number_the_column_cannot_hold_is_refused(schema, ids):
    assert schema(**ids, visit_sequence=MAX_VISIT_SEQUENCE)
    with pytest.raises(ValidationError):
        schema(**ids, visit_sequence=MAX_VISIT_SEQUENCE + 1)


def test_link_text_is_trimmed_and_blank_text_is_no_value():
    medication = TreatmentMedicationCreate(
        medication_id=1, specific_dosage="  5 mg  ", timing_instructions="   "
    )
    equipment = TreatmentEquipmentUpdate(specific_settings="")
    from_lab_result = LabResultTreatmentCreate(
        treatment_id=1, expected_frequency=" weekly "
    )

    assert medication.specific_dosage == "5 mg"
    assert medication.timing_instructions is None
    assert equipment.specific_settings is None
    assert equipment.model_fields_set == {"specific_settings"}
    assert from_lab_result.expected_frequency == "weekly"
    assert TreatmentLabResultUpdate(expected_frequency=" ").expected_frequency is None
