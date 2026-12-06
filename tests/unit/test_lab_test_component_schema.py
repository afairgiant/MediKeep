"""
Unit tests for LabTestComponent schema validation

Tests cover:
1. Full range (min and max) auto-status calculation
2. Upper bound only (e.g., "< 0.41") auto-status calculation
3. Lower bound only (e.g., "> 39") auto-status calculation
4. No range provided (status stays None)
5. Explicit status is not overridden
6. Qualitative test creation and validation
7. Qualitative auto-status calculation
8. Cross-field validation (quantitative vs qualitative)
9. Empty/whitespace qualitative value normalization (Create + Update schemas)
10. Response serialization with NULL values (regression #667)
11. Update schema cross-field validation (#667)
"""

import pytest
from pydantic import ValidationError

from app.core.constants import LAB_TEST_COMPONENT_LIMITS
from app.schemas.lab_test_component import (
    LabTestComponentCreate,
    LabTestComponentResponse,
    LabTestComponentUpdate,
)


def make_component(**overrides):
    """Helper to create a LabTestComponentCreate with sensible defaults."""
    defaults = {
        "test_name": "Test",
        "value": 5.0,
        "unit": "mg/dL",
        "lab_result_id": 1,
    }
    defaults.update(overrides)
    return LabTestComponentCreate(**defaults)


def make_qualitative_component(**overrides):
    """Helper to create a qualitative LabTestComponentCreate."""
    defaults = {
        "test_name": "HIV 1 Antibody",
        "lab_result_id": 1,
        "result_type": "qualitative",
        "qualitative_value": "negative",
        "value": None,
        "unit": None,
    }
    defaults.update(overrides)
    return LabTestComponentCreate(**defaults)


class TestAutoCalculateStatusFullRange:
    """Tests for auto-status with both ref_range_min and ref_range_max."""

    def test_normal_within_range(self):
        comp = make_component(value=5.0, ref_range_min=3.0, ref_range_max=10.0)
        assert comp.status == "normal"

    def test_high_above_max(self):
        comp = make_component(value=12.0, ref_range_min=3.0, ref_range_max=10.0)
        assert comp.status == "high"

    def test_low_below_min(self):
        comp = make_component(value=1.0, ref_range_min=3.0, ref_range_max=10.0)
        assert comp.status == "low"

    def test_normal_at_min_boundary(self):
        comp = make_component(value=3.0, ref_range_min=3.0, ref_range_max=10.0)
        assert comp.status == "normal"

    def test_normal_at_max_boundary(self):
        comp = make_component(value=10.0, ref_range_min=3.0, ref_range_max=10.0)
        assert comp.status == "normal"


class TestAutoCalculateStatusUpperBoundOnly:
    """Tests for auto-status with only ref_range_max (e.g., '< 0.41')."""

    def test_normal_below_max(self):
        comp = make_component(value=0.19, ref_range_max=0.41)
        assert comp.status == "normal"

    def test_high_above_max(self):
        comp = make_component(value=0.50, ref_range_max=0.41)
        assert comp.status == "high"

    def test_normal_at_max_boundary(self):
        comp = make_component(value=0.41, ref_range_max=0.41)
        assert comp.status == "normal"


class TestAutoCalculateStatusLowerBoundOnly:
    """Tests for auto-status with only ref_range_min (e.g., '> 39')."""

    def test_normal_above_min(self):
        comp = make_component(value=50.0, ref_range_min=39.0)
        assert comp.status == "normal"

    def test_low_below_min(self):
        comp = make_component(value=30.0, ref_range_min=39.0)
        assert comp.status == "low"

    def test_normal_at_min_boundary(self):
        comp = make_component(value=39.0, ref_range_min=39.0)
        assert comp.status == "normal"


class TestAutoCalculateStatusNoRange:
    """Tests for auto-status with no reference range data."""

    def test_status_remains_none(self):
        comp = make_component(value=5.0)
        assert comp.status is None


class TestExplicitStatusNotOverridden:
    """Tests that explicit status is preserved."""

    def test_explicit_status_with_full_range(self):
        comp = make_component(
            value=5.0,
            ref_range_min=3.0,
            ref_range_max=10.0,
            status="abnormal",
        )
        assert comp.status == "abnormal"

    def test_explicit_status_with_upper_bound(self):
        comp = make_component(
            value=0.19,
            ref_range_max=0.41,
            status="critical",
        )
        assert comp.status == "critical"

    def test_explicit_status_with_lower_bound(self):
        comp = make_component(
            value=50.0,
            ref_range_min=39.0,
            status="borderline",
        )
        assert comp.status == "borderline"


class TestQualitativeCreation:
    """Tests for creating qualitative test components."""

    def test_qualitative_negative(self):
        comp = make_qualitative_component(qualitative_value="negative")
        assert comp.result_type == "qualitative"
        assert comp.qualitative_value == "negative"
        assert comp.value is None
        assert comp.unit is None

    def test_qualitative_positive(self):
        comp = make_qualitative_component(qualitative_value="positive")
        assert comp.qualitative_value == "positive"

    def test_qualitative_detected(self):
        comp = make_qualitative_component(qualitative_value="detected")
        assert comp.qualitative_value == "detected"

    def test_qualitative_undetected(self):
        comp = make_qualitative_component(qualitative_value="undetected")
        assert comp.qualitative_value == "undetected"

    def test_qualitative_value_normalized_to_lowercase(self):
        comp = make_qualitative_component(qualitative_value="Positive")
        assert comp.qualitative_value == "positive"

    def test_qualitative_allows_ref_range_text(self):
        """ref_range_text is intentionally allowed for qualitative tests."""
        comp = make_qualitative_component(ref_range_text="Expected: Negative")
        assert comp.ref_range_text == "Expected: Negative"

    def test_invalid_qualitative_value_rejected(self):
        with pytest.raises(ValidationError, match="Qualitative value must be one of"):
            make_qualitative_component(qualitative_value="maybe")

    def test_invalid_result_type_rejected(self):
        with pytest.raises(ValidationError, match="Result type must be one of"):
            make_component(result_type="semi-quantitative")


class TestQualitativeAutoStatus:
    """Tests for auto-status calculation on qualitative tests."""

    def test_positive_auto_status_abnormal(self):
        comp = make_qualitative_component(qualitative_value="positive")
        assert comp.status == "abnormal"

    def test_negative_auto_status_normal(self):
        comp = make_qualitative_component(qualitative_value="negative")
        assert comp.status == "normal"

    def test_detected_auto_status_abnormal(self):
        comp = make_qualitative_component(qualitative_value="detected")
        assert comp.status == "abnormal"

    def test_undetected_auto_status_normal(self):
        comp = make_qualitative_component(qualitative_value="undetected")
        assert comp.status == "normal"

    def test_explicit_status_not_overridden(self):
        comp = make_qualitative_component(
            qualitative_value="positive",
            status="normal",
        )
        assert comp.status == "normal"


class TestCrossFieldValidation:
    """Tests for cross-field validation between quantitative and qualitative."""

    def test_quantitative_allows_null_value(self):
        # Values are optional on create so panel templates can be saved without pre-filled results
        comp = make_component(value=None, unit="mg/dL")
        assert comp.value is None

    def test_quantitative_unit_is_optional(self):
        comp = make_component(value=5.0, unit=None)
        assert comp.unit is None

    def test_qualitative_rejects_numeric_value(self):
        with pytest.raises(ValidationError, match="Numeric value must be empty"):
            make_qualitative_component(value=5.0)

    def test_qualitative_allows_null_qualitative_value(self):
        # qualitative_value is optional on create for the same reason as quantitative value
        comp = LabTestComponentCreate(
            test_name="HIV",
            lab_result_id=1,
            result_type="qualitative",
            qualitative_value=None,
            value=None,
            unit=None,
        )
        assert comp.qualitative_value is None

    def test_qualitative_rejects_ref_range_min(self):
        with pytest.raises(
            ValidationError, match="Reference ranges are not applicable"
        ):
            make_qualitative_component(ref_range_min=0.0)

    def test_qualitative_rejects_ref_range_max(self):
        with pytest.raises(
            ValidationError, match="Reference ranges are not applicable"
        ):
            make_qualitative_component(ref_range_max=1.0)

    def test_default_result_type_is_quantitative(self):
        comp = make_component()
        assert comp.result_type == "quantitative"

    def test_none_result_type_defaults_to_quantitative(self):
        comp = make_component(result_type=None)
        assert comp.result_type == "quantitative"


class TestQualitativeValueNormalization:
    """Tests for empty/whitespace qualitative value handling (issue #598)."""

    def test_empty_string_normalized_to_none_in_create(self):
        """Empty string qualitative_value should become None (not trigger validation error)."""
        comp = make_component(qualitative_value="")
        assert comp.qualitative_value is None

    def test_whitespace_only_normalized_to_none_in_create(self):
        comp = make_component(qualitative_value="   ")
        assert comp.qualitative_value is None

    def test_whitespace_tabs_normalized_to_none_in_create(self):
        comp = make_component(qualitative_value="\n\t")
        assert comp.qualitative_value is None

    def test_padded_valid_value_accepted_in_create(self):
        """Whitespace-padded valid values should be stripped and accepted."""
        comp = make_qualitative_component(qualitative_value=" Positive ")
        assert comp.qualitative_value == "positive"

    def test_empty_string_normalized_to_none_in_update(self):
        """Empty string qualitative_value normalizes to None. Include result_type
        to avoid triggering the cross-field 'clearing without result_type' guard."""
        update = LabTestComponentUpdate(
            qualitative_value="", result_type="quantitative", value=1.0, unit="x"
        )
        assert update.qualitative_value is None

    def test_whitespace_only_normalized_to_none_in_update(self):
        update = LabTestComponentUpdate(
            qualitative_value="   ", result_type="quantitative", value=1.0, unit="x"
        )
        assert update.qualitative_value is None

    def test_padded_valid_value_accepted_in_update(self):
        update = LabTestComponentUpdate(qualitative_value=" negative ")
        assert update.qualitative_value == "negative"

    def test_quantitative_edit_with_empty_qualitative_in_update(self):
        """The exact scenario from issue #598: editing a quantitative test sends empty qualitative_value."""
        update = LabTestComponentUpdate(
            value=150.0,
            unit="ng/mL",
            result_type="quantitative",
            qualitative_value="",
        )
        assert update.qualitative_value is None
        assert update.value == 150.0


class TestResponseSerializationRegression:
    """Regression tests for #667: Response must not crash on NULL values from DB."""

    def test_quantitative_with_null_value(self):
        """A quantitative component with value=NULL should serialize without error."""
        resp = LabTestComponentResponse(
            id=1,
            test_name="Glucose",
            lab_result_id=1,
            result_type="quantitative",
            value=None,
            unit="mg/dL",
        )
        assert resp.value is None
        assert resp.result_type == "quantitative"

    def test_quantitative_with_null_unit(self):
        """A quantitative component with unit=NULL should serialize without error."""
        resp = LabTestComponentResponse(
            id=2,
            test_name="Glucose",
            lab_result_id=1,
            result_type="quantitative",
            value=100.0,
            unit=None,
        )
        assert resp.unit is None

    def test_quantitative_with_null_value_and_unit(self):
        """Both value and unit NULL should serialize without error."""
        resp = LabTestComponentResponse(
            id=3,
            test_name="Glucose",
            lab_result_id=1,
            result_type="quantitative",
            value=None,
            unit=None,
        )
        assert resp.value is None
        assert resp.unit is None

    def test_qualitative_with_null_qualitative_value(self):
        """A qualitative component with qualitative_value=NULL should serialize."""
        resp = LabTestComponentResponse(
            id=4,
            test_name="HIV",
            lab_result_id=1,
            result_type="qualitative",
            qualitative_value=None,
            value=None,
            unit=None,
        )
        assert resp.qualitative_value is None

    def test_response_does_not_auto_calculate_status(self):
        """Response schema should not auto-calculate status."""
        resp = LabTestComponentResponse(
            id=5,
            test_name="Glucose",
            lab_result_id=1,
            result_type="quantitative",
            value=100.0,
            unit="mg/dL",
            ref_range_min=70.0,
            ref_range_max=99.0,
            status=None,
        )
        assert resp.status is None

    def test_response_does_not_reject_inverted_ref_range(self):
        """Response schema should not reject stored data with inverted ranges."""
        resp = LabTestComponentResponse(
            id=6,
            test_name="Glucose",
            lab_result_id=1,
            result_type="quantitative",
            value=100.0,
            unit="mg/dL",
            ref_range_min=200.0,
            ref_range_max=100.0,
        )
        assert resp.ref_range_min == 200.0
        assert resp.ref_range_max == 100.0

    def test_response_tolerates_over_limit_ref_range_text(self):
        """Regression #894: Response must serialize ref_range_text longer than the
        input limit. Otherwise legacy/over-limit records crash the response with
        ResponseValidationError and become unviewable and unfixable in-app."""
        long_text = "x" * (LAB_TEST_COMPONENT_LIMITS["MAX_REF_RANGE_TEXT_LENGTH"] + 50)
        resp = LabTestComponentResponse(
            id=7,
            test_name="Glucose",
            lab_result_id=1,
            result_type="quantitative",
            value=100.0,
            unit="mg/dL",
            ref_range_text=long_text,
        )
        assert resp.ref_range_text == long_text

    def test_response_tolerates_textual_value_over_5000_chars(self):
        """Response must not raise on textual_value longer than 5000 chars (DB-sourced rows)."""
        long_text = "x" * 6000
        resp = LabTestComponentResponse(
            id=8,
            test_name="Radiology Report",
            lab_result_id=1,
            result_type="textual",
            textual_value=long_text,
            value=None,
            unit=None,
        )
        assert len(resp.textual_value) == 6000

    def test_response_still_strips_textual_value(self):
        """The lenient override should still strip surrounding whitespace."""
        resp = LabTestComponentResponse(
            id=9,
            test_name="Radiology Report",
            lab_result_id=1,
            result_type="textual",
            textual_value="  findings  ",
            value=None,
            unit=None,
        )
        assert resp.textual_value == "findings"

    def test_response_accepts_status_only_result_type(self):
        """Regression: result_type="status_only" (#1025 follow-up) is synthesized
        for legacy component-less LabResults with no value, only a normal/abnormal
        interpretation. LabTestComponentBase's validator only allows quantitative/
        qualitative/textual (real, user-writable types) and previously rejected it,
        which crashed the whole /all response for any patient with such a record."""
        resp = LabTestComponentResponse(
            id=-10,
            test_name="A1C",
            lab_result_id=10,
            result_type="status_only",
            status="critical",
            value=None,
            unit=None,
        )
        assert resp.result_type == "status_only"
        assert resp.status == "critical"

    def test_response_accepts_inconclusive_status(self):
        """Regression: a status_only pseudo-component's status is copied verbatim
        from LabResult.labs_result, whose own validator allows "inconclusive" in
        addition to the LAB_TEST_COMPONENT_STATUSES a real component can have.
        Rejecting it here would crash the whole /all response."""
        resp = LabTestComponentResponse(
            id=-11,
            test_name="Culture",
            lab_result_id=11,
            result_type="status_only",
            status="inconclusive",
            value=None,
            unit=None,
        )
        assert resp.status == "inconclusive"

    def test_response_tolerates_unknown_result_type(self):
        """Regression: the response must serialize whatever result_type is
        actually stored, not just the input-side allowlist plus "status_only".
        labs_result-derived values aren't DB-constrained and the allowed set
        has moved over the app's history — a hand-edited or pre-migration row
        must not 500 the whole /all response for a patient who has one."""
        resp = LabTestComponentResponse(
            id=-12,
            test_name="Glucose",
            lab_result_id=12,
            result_type="not_a_real_type",
            value=None,
            unit=None,
        )
        assert resp.result_type == "not_a_real_type"

    def test_response_tolerates_unknown_status(self):
        """Regression: same as above for status — labs_result's own allowed
        values aren't DB-constrained either, so the response must not reject
        one outside today's known set."""
        resp = LabTestComponentResponse(
            id=-13,
            test_name="Glucose",
            lab_result_id=13,
            result_type="quantitative",
            status="not_a_real_status",
            value=100.0,
            unit="mg/dL",
        )
        assert resp.status == "not_a_real_status"

    def test_response_normalizes_status_and_result_type_case(self):
        """The lenient override still normalizes case, matching the
        auto_calculate_status/qualitative_value normalization used elsewhere."""
        resp = LabTestComponentResponse(
            id=-14,
            test_name="Glucose",
            lab_result_id=14,
            result_type="QUANTITATIVE",
            status="Normal",
            value=100.0,
            unit="mg/dL",
        )
        assert resp.result_type == "quantitative"
        assert resp.status == "normal"


class TestRefRangeTextLength:
    """Length validation for ref_range_text on the input paths (#894).

    The write paths must reject over-limit text symmetrically so it can never be
    persisted and then crash reads, while the limit is generous enough for
    multi-line alternative ranges.
    """

    def test_create_accepts_text_at_limit(self):
        text = "N" * LAB_TEST_COMPONENT_LIMITS["MAX_REF_RANGE_TEXT_LENGTH"]
        comp = make_component(ref_range_text=text)
        assert comp.ref_range_text == text

    def test_create_rejects_text_over_limit(self):
        text = "N" * (LAB_TEST_COMPONENT_LIMITS["MAX_REF_RANGE_TEXT_LENGTH"] + 1)
        with pytest.raises(
            ValidationError, match="Reference range text must be less than"
        ):
            make_component(ref_range_text=text)

    def test_update_accepts_text_at_limit(self):
        text = "N" * LAB_TEST_COMPONENT_LIMITS["MAX_REF_RANGE_TEXT_LENGTH"]
        update = LabTestComponentUpdate(ref_range_text=text)
        assert update.ref_range_text == text

    def test_update_rejects_text_over_limit(self):
        """Regression #894: the unguarded Update path is how over-limit text got
        persisted in the first place."""
        text = "N" * (LAB_TEST_COMPONENT_LIMITS["MAX_REF_RANGE_TEXT_LENGTH"] + 1)
        with pytest.raises(
            ValidationError, match="Reference range text must be less than"
        ):
            LabTestComponentUpdate(ref_range_text=text)

    def test_update_strips_ref_range_text(self):
        update = LabTestComponentUpdate(ref_range_text="  Negative  ")
        assert update.ref_range_text == "Negative"

    def test_update_empty_ref_range_text_normalized_to_none(self):
        update = LabTestComponentUpdate(ref_range_text="   ")
        assert update.ref_range_text is None


class TestUpdateCrossFieldValidation:
    """Tests for LabTestComponentUpdate cross-field validation (#667)."""

    def test_clearing_value_on_quantitative_rejected(self):
        with pytest.raises(ValidationError, match="Value cannot be cleared"):
            LabTestComponentUpdate(
                result_type="quantitative",
                value=None,
                unit="mg/dL",
            )

    def test_clearing_unit_on_quantitative_accepted(self):
        update = LabTestComponentUpdate(
            result_type="quantitative",
            value=5.0,
            unit="",
        )
        assert update.unit is None

    def test_clearing_qualitative_value_on_qualitative_rejected(self):
        with pytest.raises(
            ValidationError, match="Qualitative value cannot be cleared"
        ):
            LabTestComponentUpdate(
                result_type="qualitative",
                qualitative_value="",
            )

    def test_updating_value_on_quantitative_accepted(self):
        update = LabTestComponentUpdate(
            result_type="quantitative",
            value=42.0,
            unit="mg/dL",
        )
        assert update.value == 42.0

    def test_unrelated_fields_skip_validation(self):
        """Updating non-result-type fields should not trigger cross-field validation."""
        update = LabTestComponentUpdate(notes="Updated notes")
        assert update.notes == "Updated notes"

    def test_updating_only_unit_accepted(self):
        """Updating just unit without result_type should pass (not clearing)."""
        update = LabTestComponentUpdate(unit="mmol/L")
        assert update.unit == "mmol/L"

    def test_clearing_value_without_result_type_rejected(self):
        """Clearing value without specifying result_type is ambiguous."""
        with pytest.raises(ValidationError, match="result_type must be provided"):
            LabTestComponentUpdate(value=None)

    def test_clearing_unit_without_result_type_accepted(self):
        """Clearing unit is allowed since unit is optional for quantitative tests."""
        update = LabTestComponentUpdate(unit="")
        assert update.unit is None

    def test_switching_to_quantitative_requires_value(self):
        """Changing result_type to quantitative must include value; unit is optional."""
        with pytest.raises(ValidationError, match="value must be provided"):
            LabTestComponentUpdate(result_type="quantitative")

    def test_switching_to_quantitative_without_unit_accepted(self):
        """Changing result_type to quantitative with value but no unit is valid."""
        update = LabTestComponentUpdate(result_type="quantitative", value=42.0)
        assert update.result_type == "quantitative"
        assert update.value == 42.0
        assert update.unit is None

    def test_switching_to_qualitative_requires_qualitative_value(self):
        """Changing result_type to qualitative must include qualitative_value."""
        with pytest.raises(ValidationError, match="qualitative_value must be provided"):
            LabTestComponentUpdate(result_type="qualitative")

    def test_switching_to_quantitative_with_all_fields_accepted(self):
        update = LabTestComponentUpdate(
            result_type="quantitative",
            value=5.0,
            unit="mg/dL",
        )
        assert update.result_type == "quantitative"
        assert update.value == 5.0

    def test_switching_to_qualitative_with_qualitative_value_accepted(self):
        update = LabTestComponentUpdate(
            result_type="qualitative",
            qualitative_value="positive",
        )
        assert update.result_type == "qualitative"
        assert update.qualitative_value == "positive"

    def test_updating_value_without_result_type_accepted(self):
        """Updating value (not clearing) without result_type is fine."""
        update = LabTestComponentUpdate(value=42.0)
        assert update.value == 42.0


class TestUpdateCanonicalTestNameNormalization:
    """Empty / whitespace canonical_test_name must normalize to None on update.

    Regression: the TestComponentEditModal always submits
    ``canonical_test_name: ''`` when the user hasn't linked to a standard test.
    Without this validator, the DB stored "" and the trend-grouping query
    excluded the row from its own trend, delinking it from sibling components.
    """

    def test_empty_string_normalized_to_none(self):
        update = LabTestComponentUpdate(canonical_test_name="")
        assert update.canonical_test_name is None

    def test_whitespace_only_normalized_to_none(self):
        update = LabTestComponentUpdate(canonical_test_name="   ")
        assert update.canonical_test_name is None

    def test_none_stays_none(self):
        update = LabTestComponentUpdate(canonical_test_name=None)
        assert update.canonical_test_name is None

    def test_valid_value_preserved_and_stripped(self):
        update = LabTestComponentUpdate(canonical_test_name="  Hemoglobin  ")
        assert update.canonical_test_name == "Hemoglobin"

    def test_unset_field_stays_unset(self):
        """If the caller doesn't include the field, exclude_unset still skips it."""
        update = LabTestComponentUpdate(value=10.0)
        assert "canonical_test_name" not in update.model_dump(exclude_unset=True)


class TestAbbreviationAndCodeAreCapitalised:
    """An abbreviation and a test code are kept in capitals, on create and on update."""

    @pytest.mark.parametrize("field", ["abbreviation", "test_code"])
    def test_create_and_update_give_capitals_without_outer_spaces(self, field):
        created = make_component(**{field: "  glu-1a "})
        updated = LabTestComponentUpdate(**{field: "  glu-1a "})

        assert getattr(created, field) == "GLU-1A"
        assert getattr(updated, field) == "GLU-1A"

    @pytest.mark.parametrize("field", ["abbreviation", "test_code"])
    def test_blank_is_no_value_and_unset_stays_unset(self, field):
        assert getattr(make_component(**{field: "   "}), field) is None
        assert getattr(LabTestComponentUpdate(**{field: "   "}), field) is None
        assert field not in LabTestComponentUpdate(value=1.0).model_dump(
            exclude_unset=True
        )
