"""
Tests for LabTestComponent CRUD operations.
"""

import pytest
from datetime import date
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.crud.lab_test_component import (
    _unit_matches,
    apply_unit_filter,
    lab_test_component as lab_test_component_crud,
)
from app.crud.lab_result import lab_result as lab_result_crud
from app.crud.patient import patient as patient_crud
from app.models.models import LabTestComponent
from tests.utils.user import create_random_user
from app.schemas.lab_test_component import (
    LabTestComponentCreate,
    LabTestComponentUpdate,
    LabTestComponentBulkCreate,
)
from app.schemas.lab_result import LabResultCreate
from app.schemas.patient import PatientCreate
from app.services.canonical_test_matching import canonical_test_matching


class TestLabTestComponentCRUD:
    """Test LabTestComponent CRUD operations."""

    @pytest.fixture
    def test_patient(self, db_session: Session, test_user):
        """Create a test patient for lab test component tests."""
        patient_data = PatientCreate(
            first_name="John",
            last_name="Doe",
            birth_date=date(1990, 1, 1),
            gender="M",
            address="123 Main St",
        )
        return patient_crud.create_for_user(
            db_session, user_id=test_user.id, patient_data=patient_data
        )

    @pytest.fixture
    def test_lab_result(self, db_session: Session, test_patient):
        """Create a test lab result for component tests."""
        lab_result_data = LabResultCreate(
            patient_id=test_patient.id,
            test_name="Complete Blood Count",
            test_category="blood work",
            status="completed",
            completed_date=date(2024, 1, 15),
        )
        return lab_result_crud.create(db_session, obj_in=lab_result_data)

    def test_create_lab_test_component(self, db_session: Session, test_lab_result):
        """Test creating a lab test component."""
        component_data = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="Hemoglobin",
            abbreviation="HGB",
            value=14.5,
            unit="g/dL",
            ref_range_min=12.0,
            ref_range_max=16.0,
            status="normal",
            category="hematology",
        )

        component = lab_test_component_crud.create(db_session, obj_in=component_data)

        assert component is not None
        assert component.test_name == "Hemoglobin"
        assert component.abbreviation == "HGB"
        assert component.value == 14.5
        assert component.status == "normal"
        assert component.lab_result_id == test_lab_result.id
        assert component.canonical_test_name is None  # Not set by default

    def test_create_lab_test_component_with_canonical_name(
        self, db_session: Session, test_lab_result
    ):
        """Test creating a lab test component with canonical test name."""
        component_data = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="HGB",
            abbreviation="HGB",
            value=14.5,
            unit="g/dL",
            ref_range_min=12.0,
            ref_range_max=16.0,
            status="normal",
            category="hematology",
            canonical_test_name="Hemoglobin",
        )

        component = lab_test_component_crud.create(db_session, obj_in=component_data)

        assert component is not None
        assert component.test_name == "HGB"
        assert component.canonical_test_name == "Hemoglobin"

    def test_get_by_lab_result(self, db_session: Session, test_lab_result):
        """Test getting all components for a lab result."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Hemoglobin",
                value=14.5,
                unit="g/dL",
                display_order=1,
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="White Blood Cells",
                value=7.5,
                unit="K/uL",
                display_order=2,
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Platelets",
                value=250,
                unit="K/uL",
                display_order=3,
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        components = lab_test_component_crud.get_by_lab_result(
            db_session, lab_result_id=test_lab_result.id
        )

        assert len(components) == 3
        # Should be ordered by display_order
        assert components[0].display_order <= components[1].display_order

    def test_get_by_test_name(self, db_session: Session, test_lab_result):
        """Test getting components by test name."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Glucose",
                value=95,
                unit="mg/dL",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Glucose Fasting",
                value=90,
                unit="mg/dL",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Cholesterol",
                value=180,
                unit="mg/dL",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        glucose_results = lab_test_component_crud.get_by_test_name(
            db_session, test_name="Glucose"
        )

        assert len(glucose_results) == 2

    def test_get_by_abbreviation(self, db_session: Session, test_lab_result):
        """Test getting components by abbreviation."""
        component_data = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="Hemoglobin A1c",
            abbreviation="HBA1C",
            value=5.7,
            unit="%",
        )
        lab_test_component_crud.create(db_session, obj_in=component_data)

        results = lab_test_component_crud.get_by_abbreviation(
            db_session, abbreviation="HBA1C"
        )

        assert len(results) == 1
        assert results[0].abbreviation == "HBA1C"

    def test_get_by_category(self, db_session: Session, test_lab_result):
        """Test getting components by category."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 1",
                value=10,
                unit="unit",
                category="hematology",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 2",
                value=20,
                unit="unit",
                category="chemistry",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 3",
                value=30,
                unit="unit",
                category="hematology",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        hematology = lab_test_component_crud.get_by_category(
            db_session, category="hematology"
        )

        assert len(hematology) == 2
        assert all(c.category == "hematology" for c in hematology)

    def test_get_by_status(self, db_session: Session, test_lab_result):
        """Test getting components by status."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Normal Test",
                value=10,
                unit="unit",
                status="normal",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="High Test",
                value=50,
                unit="unit",
                status="high",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Another Normal",
                value=15,
                unit="unit",
                status="normal",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        normal_results = lab_test_component_crud.get_by_status(
            db_session, status="normal"
        )

        assert len(normal_results) == 2
        assert all(c.status == "normal" for c in normal_results)

    def test_get_abnormal_results(self, db_session: Session, test_lab_result):
        """Test getting abnormal results."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Normal",
                value=10,
                unit="unit",
                status="normal",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="High",
                value=50,
                unit="unit",
                status="high",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Low",
                value=2,
                unit="unit",
                status="low",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Critical",
                value=1,
                unit="unit",
                status="critical",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        abnormal = lab_test_component_crud.get_abnormal_results(
            db_session, lab_result_id=test_lab_result.id
        )

        assert len(abnormal) == 3
        statuses = [c.status for c in abnormal]
        assert "normal" not in statuses

    def test_get_critical_results(self, db_session: Session, test_lab_result):
        """Test getting critical results."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Normal Test",
                value=10,
                unit="unit",
                status="normal",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Critical Test",
                value=0.5,
                unit="unit",
                status="critical",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        critical = lab_test_component_crud.get_critical_results(
            db_session, lab_result_id=test_lab_result.id
        )

        assert len(critical) == 1
        assert critical[0].status == "critical"

    def test_search_components(self, db_session: Session, test_lab_result):
        """Test searching components."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Blood Glucose",
                abbreviation="GLU",
                value=95,
                unit="mg/dL",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Glucose Tolerance",
                value=140,
                unit="mg/dL",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Cholesterol",
                value=180,
                unit="mg/dL",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        results = lab_test_component_crud.search_components(
            db_session, query_text="Glucose"
        )

        assert len(results) == 2

    def test_bulk_create(self, db_session: Session, test_lab_result):
        """Test bulk creating components."""
        components = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 1",
                value=10,
                unit="unit",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 2",
                value=20,
                unit="unit",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 3",
                value=30,
                unit="unit",
            ),
        ]

        bulk_data = LabTestComponentBulkCreate(
            lab_result_id=test_lab_result.id, components=components
        )

        created = lab_test_component_crud.bulk_create(db_session, obj_in=bulk_data)

        assert len(created) == 3
        assert all(c.lab_result_id == test_lab_result.id for c in created)

    def test_bulk_create_with_canonical_names(
        self, db_session: Session, test_lab_result
    ):
        """Test bulk creating components with canonical test names."""
        components = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="WBC",
                value=7.5,
                unit="K/uL",
                canonical_test_name="White Blood Cell Count",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="HGB",
                value=14.5,
                unit="g/dL",
                canonical_test_name="Hemoglobin",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="PLT",
                value=250,
                unit="K/uL",
                canonical_test_name="Platelet Count",
            ),
        ]

        bulk_data = LabTestComponentBulkCreate(
            lab_result_id=test_lab_result.id, components=components
        )

        created = lab_test_component_crud.bulk_create(db_session, obj_in=bulk_data)

        assert len(created) == 3
        assert created[0].canonical_test_name == "White Blood Cell Count"
        assert created[1].canonical_test_name == "Hemoglobin"
        assert created[2].canonical_test_name == "Platelet Count"

    def test_get_statistics_by_lab_result(self, db_session: Session, test_lab_result):
        """Test getting statistics for a lab result."""
        components_data = [
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 1",
                value=10,
                unit="unit",
                status="normal",
                category="hematology",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 2",
                value=50,
                unit="unit",
                status="high",
                category="chemistry",
            ),
            LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name="Test 3",
                value=1,
                unit="unit",
                status="critical",
                category="hematology",
            ),
        ]

        for comp_data in components_data:
            lab_test_component_crud.create(db_session, obj_in=comp_data)

        stats = lab_test_component_crud.get_statistics_by_lab_result(
            db_session, lab_result_id=test_lab_result.id
        )

        assert stats["total_components"] == 3
        assert stats["normal_count"] == 1
        assert stats["critical_count"] == 1
        assert stats["abnormal_count"] == 2
        assert "hematology" in stats["category_breakdown"]
        assert stats["category_breakdown"]["hematology"] == 2

    def test_delete_by_lab_result(self, db_session: Session, test_lab_result):
        """Test deleting all components for a lab result."""
        # Create components
        for i in range(3):
            component_data = LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name=f"Test {i+1}",
                value=10 + i,
                unit="unit",
            )
            lab_test_component_crud.create(db_session, obj_in=component_data)

        # Delete all
        deleted_count = lab_test_component_crud.delete_by_lab_result(
            db_session, lab_result_id=test_lab_result.id
        )

        assert deleted_count == 3

        # Verify deleted
        remaining = lab_test_component_crud.get_by_lab_result(
            db_session, lab_result_id=test_lab_result.id
        )
        assert len(remaining) == 0

    def test_get_unique_test_names(self, db_session: Session, test_lab_result):
        """Test getting unique test names."""
        test_names = ["Hemoglobin", "Glucose", "Cholesterol", "Hemoglobin"]

        for i, name in enumerate(test_names):
            component_data = LabTestComponentCreate(
                lab_result_id=test_lab_result.id,
                test_name=name,
                value=10 + i,
                unit="unit",
            )
            lab_test_component_crud.create(db_session, obj_in=component_data)

        unique_names = lab_test_component_crud.get_unique_test_names(db_session)

        assert len(unique_names) == 3

    def test_update_component(self, db_session: Session, test_lab_result):
        """Test updating a component."""
        component_data = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="Original Test",
            value=10,
            unit="mg/dL",
            status="normal",
        )
        created = lab_test_component_crud.create(db_session, obj_in=component_data)

        update_data = LabTestComponentUpdate(
            value=15, status="high", notes="Updated value"
        )

        updated = lab_test_component_crud.update(
            db_session, db_obj=created, obj_in=update_data
        )

        assert updated.value == 15
        assert updated.status == "high"
        assert updated.notes == "Updated value"
        assert updated.test_name == "Original Test"  # Unchanged

    def test_update_component_canonical_name(
        self, db_session: Session, test_lab_result
    ):
        """Test updating a component's canonical test name."""
        component_data = LabTestComponentCreate(
            lab_result_id=test_lab_result.id, test_name="WBC", value=7.5, unit="K/uL"
        )
        created = lab_test_component_crud.create(db_session, obj_in=component_data)

        # Initially no canonical name
        assert created.canonical_test_name is None

        # Update with canonical name
        update_data = LabTestComponentUpdate(
            canonical_test_name="White Blood Cell Count"
        )

        updated = lab_test_component_crud.update(
            db_session, db_obj=created, obj_in=update_data
        )

        assert updated.canonical_test_name == "White Blood Cell Count"
        assert updated.test_name == "WBC"  # Original name unchanged

    def test_delete_component(self, db_session: Session, test_lab_result):
        """Test deleting a single component."""
        component_data = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="To Delete",
            value=10,
            unit="unit",
        )
        created = lab_test_component_crud.create(db_session, obj_in=component_data)
        component_id = created.id

        deleted = lab_test_component_crud.delete(db_session, id=component_id)

        assert deleted is not None
        assert deleted.id == component_id

        # Verify deleted
        retrieved = lab_test_component_crud.get(db_session, id=component_id)
        assert retrieved is None

    def test_auto_calculate_status(self, db_session: Session, test_lab_result):
        """Test auto-calculation of status based on reference ranges."""
        # Low value
        low_component = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="Low Test",
            value=5,
            unit="unit",
            ref_range_min=10,
            ref_range_max=20,
        )
        low_created = lab_test_component_crud.create(db_session, obj_in=low_component)
        assert low_created.status == "low"

        # High value
        high_component = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="High Test",
            value=25,
            unit="unit",
            ref_range_min=10,
            ref_range_max=20,
        )
        high_created = lab_test_component_crud.create(db_session, obj_in=high_component)
        assert high_created.status == "high"

        # Normal value
        normal_component = LabTestComponentCreate(
            lab_result_id=test_lab_result.id,
            test_name="Normal Test",
            value=15,
            unit="unit",
            ref_range_min=10,
            ref_range_max=20,
        )
        normal_created = lab_test_component_crud.create(
            db_session, obj_in=normal_component
        )
        assert normal_created.status == "normal"


class TestUnitScopedTrending:
    """
    Trend grouping must key on (test_name, unit), not test_name alone, so the
    same analyte recorded in different units (e.g. Calcium mg/L vs mmol/L) is
    not merged into a misleading single series.
    """

    @pytest.fixture
    def test_patient(self, db_session: Session, test_user):
        patient_data = PatientCreate(
            first_name="Unit",
            last_name="Tester",
            birth_date=date(1985, 5, 5),
            gender="M",
            address="Unit St",
        )
        return patient_crud.create_for_user(
            db_session, user_id=test_user.id, patient_data=patient_data
        )

    @pytest.fixture
    def seeded_calcium(self, db_session: Session, test_patient):
        """Seed three Calcium readings: two mg/L, one mmol/L, across two lab results."""
        lab1 = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Chem Panel A",
                test_category="blood work",
                status="completed",
                completed_date=date(2026, 1, 10),
            ),
        )
        lab2 = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Chem Panel B",
                test_category="blood work",
                status="completed",
                completed_date=date(2026, 2, 10),
            ),
        )
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab1.id, test_name="Calcium", value=97.0, unit="mg/L"
            ),
        )
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab1.id, test_name="Calcium", value=2.43, unit="mmol/L"
            ),
        )
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab2.id, test_name="Calcium", value=100.0, unit="mg/L"
            ),
        )
        return test_patient

    def test_get_by_patient_and_test_name_filters_by_unit(
        self, db_session: Session, seeded_calcium
    ):
        """Providing a unit filter returns only rows with that unit."""
        mg_rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_calcium.id,
            test_name="Calcium",
            unit="mg/L",
        )
        mmol_rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_calcium.id,
            test_name="Calcium",
            unit="mmol/L",
        )
        assert {r.value for r in mg_rows} == {97.0, 100.0}
        assert {r.value for r in mmol_rows} == {2.43}

    def test_get_by_patient_and_test_name_unit_is_case_insensitive(
        self, db_session: Session, seeded_calcium
    ):
        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_calcium.id,
            test_name="Calcium",
            unit="MG/L",
        )
        assert {r.value for r in rows} == {97.0, 100.0}

    def test_get_by_patient_and_test_name_legacy_no_unit_returns_all(
        self, db_session: Session, seeded_calcium
    ):
        """Passing unit=None is the legacy path and still merges all units."""
        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_calcium.id,
            test_name="Calcium",
        )
        assert len(rows) == 3

    def test_get_by_patient_and_test_name_empty_unit_matches_null(
        self, db_session: Session, test_patient
    ):
        """Empty-string unit filter matches rows with no recorded unit."""
        lab = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Qual Panel",
                test_category="blood work",
                status="completed",
                completed_date=date(2026, 3, 1),
            ),
        )
        # Qualitative component has no unit
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab.id,
                test_name="HIV Screen",
                result_type="qualitative",
                qualitative_value="negative",
            ),
        )
        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=test_patient.id,
            test_name="HIV Screen",
            unit="",
        )
        assert len(rows) == 1
        assert rows[0].unit in (None, "")

    def test_get_by_patient_and_test_name_includes_legacy_results(
        self, db_session: Session, test_patient
    ):
        """Legacy (component-less) LabResults matching by test_name appear in trend data (#1014)."""
        lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Ferritin",
                status="completed",
                completed_date=date(2024, 1, 1),
                value=50.0,
                unit="ng/mL",
            ),
        )
        newer_lr = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Ferritin",
                status="completed",
                completed_date=date(2024, 6, 1),
            ),
        )
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=newer_lr.id, test_name="Ferritin", value=60.0, unit="ng/mL"
            ),
        )

        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=test_patient.id,
            test_name="Ferritin",
        )
        assert {r.value for r in rows} == {50.0, 60.0}
        # Newest (real component) first
        assert rows[0].value == 60.0
        legacy_row = next(r for r in rows if r.value == 50.0)
        assert legacy_row.is_legacy is True

    def test_get_by_patient_and_test_name_trims_trailing_punctuation_on_query_param(
        self, db_session: Session, test_patient
    ):
        """A query test_name with trailing punctuation/whitespace must still match a
        legacy LabResult whose stored test_name has none (#1014 review fix): both
        sides of the comparison need the same rtrim normalization, not just the column."""
        lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Ferritin",
                status="completed",
                completed_date=date(2024, 1, 1),
                value=50.0,
                unit="ng/mL",
            ),
        )

        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=test_patient.id,
            test_name="Ferritin, ",
        )
        assert {r.value for r in rows} == {50.0}

    def test_component_catalog_splits_entries_by_unit(
        self, db_session: Session, seeded_calcium
    ):
        """Catalog groups by (name, unit) so each unit gets its own entry."""
        result = lab_test_component_crud.get_component_catalog(
            db_session, patient_id=seeded_calcium.id
        )
        calcium_entries = [
            e for e in result["items"] if e.test_name.lower() == "calcium"
        ]
        assert len(calcium_entries) == 2
        by_unit = {e.unit: e for e in calcium_entries}
        assert set(by_unit) == {"mg/L", "mmol/L"}
        assert by_unit["mg/L"].reading_count == 2
        assert by_unit["mmol/L"].reading_count == 1


class TestCanonicalTestNameEmptyStringFallback:
    """
    Components with canonical_test_name equal to "" must behave the same as
    NULL in the trend-grouping query — both should fall back to matching on
    raw test_name. The sync service intentionally writes "" to mark
    "processed but unmatched" (see app/services/test_library_sync.py), and
    the TestComponentEditModal previously submitted "" on save.

    Pre-fix regression: an edited custom-named component had canonical="" and
    was excluded from its own trend, breaking the chart and delinking it from
    sibling components with canonical=NULL.
    """

    @pytest.fixture
    def test_patient(self, db_session: Session, test_user):
        patient_data = PatientCreate(
            first_name="Canon",
            last_name="Tester",
            birth_date=date(1990, 1, 1),
            gender="F",
            address="Canonical Ave",
        )
        return patient_crud.create_for_user(
            db_session, user_id=test_user.id, patient_data=patient_data
        )

    @pytest.fixture
    def seeded_custom_and_canonical(self, db_session: Session, test_patient):
        """Seed three components sharing test_name='MyCustomTest' in distinct states.

        - null_comp: canonical_test_name = NULL (newly created, never synced)
        - empty_comp: canonical_test_name = "" (processed, no library match;
          also the state produced by the edit modal pre-fix)
        - linked_comp: canonical_test_name = "Hemoglobin" (linked to standard)
        """
        lab = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Custom Panel",
                test_category="blood work",
                status="completed",
                completed_date=date(2026, 1, 10),
            ),
        )
        null_comp = lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab.id,
                test_name="MyCustomTest",
                value=10.0,
                unit="mg/dL",
            ),
        )
        empty_comp = lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab.id,
                test_name="MyCustomTest",
                value=20.0,
                unit="mg/dL",
            ),
        )
        # Raw UPDATE: schema normalizes "" -> None, so we must bypass it to simulate sync state.
        db_session.query(LabTestComponent).filter(
            LabTestComponent.id == empty_comp.id
        ).update({LabTestComponent.canonical_test_name: ""})
        db_session.commit()
        db_session.refresh(empty_comp)
        assert empty_comp.canonical_test_name == ""

        linked_comp = lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab.id,
                test_name="MyCustomTest",  # Same raw name as the other two
                value=14.0,
                unit="g/dL",
                canonical_test_name="Hemoglobin",
            ),
        )
        return {
            "patient": test_patient,
            "null": null_comp,
            "empty": empty_comp,
            "linked": linked_comp,
        }

    def test_query_for_custom_name_includes_null_and_empty(
        self, db_session: Session, seeded_custom_and_canonical
    ):
        """Querying by the custom test_name returns both the NULL and the
        empty-canonical components, excluding the one linked elsewhere."""
        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_custom_and_canonical["patient"].id,
            test_name="MyCustomTest",
        )
        returned_ids = {r.id for r in rows}
        assert seeded_custom_and_canonical["null"].id in returned_ids
        assert seeded_custom_and_canonical["empty"].id in returned_ids
        assert seeded_custom_and_canonical["linked"].id not in returned_ids

    def test_query_for_canonical_name_excludes_fallback_rows(
        self, db_session: Session, seeded_custom_and_canonical
    ):
        """Querying by the canonical name returns only the linked component,
        not the NULL/empty ones that share the same raw test_name."""
        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_custom_and_canonical["patient"].id,
            test_name="Hemoglobin",
        )
        returned_ids = {r.id for r in rows}
        assert returned_ids == {seeded_custom_and_canonical["linked"].id}

    def test_whitespace_only_canonical_treated_as_empty(
        self, db_session: Session, seeded_custom_and_canonical
    ):
        """Whitespace-only canonical_test_name falls back to test_name matching,
        same as NULL / "". Defends against direct DB writes that bypass validators."""
        db_session.query(LabTestComponent).filter(
            LabTestComponent.id == seeded_custom_and_canonical["empty"].id
        ).update({LabTestComponent.canonical_test_name: "   "})
        db_session.commit()

        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db_session,
            patient_id=seeded_custom_and_canonical["patient"].id,
            test_name="MyCustomTest",
        )
        assert seeded_custom_and_canonical["empty"].id in {r.id for r in rows}


class TestGetAllForPatient:
    """Tests for get_all_for_patient CRUD method."""

    @pytest.fixture
    def two_patients(self, db_session: Session, test_user):
        """Create two patients (under separate users), each with a lab result and a component."""
        # test_user owns p1; a fresh random user owns p2 to satisfy one-patient-per-user constraint
        other_user_data = create_random_user(db_session)

        p1 = patient_crud.create_for_user(
            db_session,
            user_id=test_user.id,
            patient_data=PatientCreate(
                first_name="Alice", last_name="A", birth_date=date(1985, 3, 1), gender="F"
            ),
        )
        p2 = patient_crud.create_for_user(
            db_session,
            user_id=other_user_data["user"].id,
            patient_data=PatientCreate(
                first_name="Bob", last_name="B", birth_date=date(1990, 6, 15), gender="M"
            ),
        )
        lr1 = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=p1.id, test_name="CBC", status="completed",
                completed_date=date(2024, 1, 10),
            ),
        )
        lr2 = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=p2.id, test_name="BMP", status="completed",
                completed_date=date(2024, 2, 20),
            ),
        )
        c1 = lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(lab_result_id=lr1.id, test_name="Hemoglobin", value=14.2, unit="g/dL"),
        )
        c2 = lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(lab_result_id=lr2.id, test_name="Sodium", value=140.0, unit="mEq/L"),
        )
        return {"p1": p1, "p2": p2, "lr1": lr1, "lr2": lr2, "c1": c1, "c2": c2}

    def test_returns_only_components_for_given_patient(self, db_session: Session, two_patients):
        """Components for patient 1 must not include components belonging to patient 2."""
        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        ids = {r.id for r in results}
        assert two_patients["c1"].id in ids
        assert two_patients["c2"].id not in ids

    def test_limit_is_respected(self, db_session: Session, two_patients):
        """limit parameter caps the returned row count."""
        p1_id = two_patients["p1"].id
        lr_id = two_patients["lr1"].id
        for i in range(5):
            lab_test_component_crud.create(
                db_session,
                obj_in=LabTestComponentCreate(lab_result_id=lr_id, test_name=f"Extra {i}", value=float(i), unit="unit"),
            )
        all_results = lab_test_component_crud.get_all_for_patient(db_session, patient_id=p1_id)
        assert len(all_results) == 6  # 1 original + 5 new
        limited = lab_test_component_crud.get_all_for_patient(db_session, patient_id=p1_id, limit=3)
        assert len(limited) == 3

    def test_parent_lab_result_is_eagerly_loaded(self, db_session: Session, two_patients):
        """Each component must have its parent lab_result populated by the query (joinedload)."""
        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        assert len(results) >= 1
        component = next(r for r in results if r.id == two_patients["c1"].id)
        assert "lab_result" not in sa_inspect(component).unloaded, (
            "lab_result relationship was not eagerly loaded"
        )
        assert component.lab_result is not None
        assert component.lab_result.id == two_patients["lr1"].id

    def test_legacy_lab_result_with_value_is_synthesized(
        self, db_session: Session, two_patients
    ):
        """A component-less LabResult with a value is included as a legacy pseudo-component (#1014)."""
        legacy_lr = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=two_patients["p1"].id,
                test_name="Vitamin D",
                status="completed",
                completed_date=date(2024, 3, 1),
                value=32.0,
                unit="ng/mL",
            ),
        )
        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        legacy = next(r for r in results if r.lab_result_id == legacy_lr.id)
        assert legacy.is_legacy is True
        assert legacy.test_name == "Vitamin D"
        assert legacy.value == 32.0
        assert legacy.unit == "ng/mL"
        # Real components remain unmarked
        real = next(r for r in results if r.id == two_patients["c1"].id)
        assert getattr(real, "is_legacy", False) is False
        # Synthesized ids never collide with real component ids
        assert legacy.id != two_patients["c1"].id
        assert legacy.id != two_patients["c2"].id

    def test_legacy_lab_result_with_no_dates_sorts_last_not_backfilled(
        self, db_session: Session, two_patients
    ):
        """A legacy LabResult with neither completed_date nor created_at must keep
        created_at as None (not backfilled to "now") and sort after dated results —
        backfilling to the current time would make an old, date-less result look
        like the most recent one (#1014 review fix)."""
        legacy_lr = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=two_patients["p1"].id,
                test_name="Undated Legacy",
                status="completed",
                value=1.5,
                unit="x",
            ),
        )
        # Rows saved before #1376 have no dates; new rows always get them
        legacy_lr.created_at = None
        legacy_lr.updated_at = None
        db_session.commit()
        assert legacy_lr.completed_date is None

        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        legacy = next(r for r in results if r.lab_result_id == legacy_lr.id)
        assert legacy.created_at is None
        # The dated component (lr1/c1, completed_date=2024-01-10) must sort before it
        dated = next(r for r in results if r.id == two_patients["c1"].id)
        assert results.index(dated) < results.index(legacy)

    def test_legacy_lab_result_without_value_is_excluded(
        self, db_session: Session, two_patients
    ):
        """A component-less LabResult with no value has nothing to show and is excluded."""
        lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=two_patients["p1"].id,
                test_name="Pending Test",
                status="ordered",
            ),
        )
        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        assert all(r.test_name != "Pending Test" for r in results)

    def test_legacy_lab_result_with_status_but_no_value_is_synthesized_as_status_only(
        self, db_session: Session, two_patients
    ):
        """A component-less LabResult with a normal/abnormal interpretation but no
        numeric value is included as a "status_only" pseudo-component, instead of
        being excluded like a truly empty result (#1025 follow-up: the original fix
        only synthesized rows that had a numeric value, so a record that only ever
        recorded normal/abnormal never appeared in Test Result mode)."""
        legacy_lr = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=two_patients["p1"].id,
                test_name="A1C",
                status="completed",
                completed_date=date(2024, 3, 1),
                labs_result="abnormal",
            ),
        )
        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        legacy = next(r for r in results if r.lab_result_id == legacy_lr.id)
        assert legacy.is_legacy is True
        assert legacy.value is None
        assert legacy.status == "abnormal"
        assert legacy.result_type == "status_only"

    def test_legacy_lab_result_with_blank_labs_result_is_excluded(
        self, db_session: Session, two_patients
    ):
        """A component-less LabResult with labs_result="" (blank, not NULL) has
        nothing to show and must be excluded the same as a truly empty one.

        LabResultCreate's own validator normalizes "" to None on write, so this
        can only be reproduced with a raw UPDATE - the same technique the
        canonical_test_name "" tests above use to simulate a pre-existing row
        written before that normalization existed, or edited directly in the
        database (found live on a production database during #1025 follow-up)."""
        from app.models.labs import LabResult

        blank_lr = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=two_patients["p1"].id,
                test_name="Blank Result",
                status="completed",
            ),
        )
        db_session.query(LabResult).filter(LabResult.id == blank_lr.id).update(
            {LabResult.labs_result: ""}
        )
        db_session.commit()

        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        assert all(r.lab_result_id != blank_lr.id for r in results)

    def test_legacy_result_with_components_is_not_duplicated(
        self, db_session: Session, two_patients
    ):
        """A LabResult that has real components is not also synthesized as legacy,
        even though it also carries a value on its own flat fields."""
        lr = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=two_patients["p1"].id,
                test_name="Mixed Panel",
                status="completed",
                value=1.0,
                unit="x",
            ),
        )
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lr.id, test_name="Component A", value=5.0, unit="x"
            ),
        )
        results = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=two_patients["p1"].id
        )
        matching = [r for r in results if r.lab_result_id == lr.id]
        assert len(matching) == 1
        assert matching[0].test_name == "Component A"


class TestRecordedDateSortExprNullsLast:
    """ORDER BY ... DESC defaults to NULLS FIRST on PostgreSQL (production) but
    NULLS LAST on SQLite (the test DB used everywhere else in this file) — a plain
    behavioral test here would pass either way and couldn't catch a regression.
    Compile against the postgresql dialect directly to pin the actual production
    behavior (#1014 review fix)."""

    def test_emits_explicit_nulls_last_for_postgresql(self):
        from sqlalchemy.dialects import postgresql

        from app.crud.lab_test_component import _recorded_date_sort_expr
        from app.models.labs import LabResult

        expr = _recorded_date_sort_expr(LabResult.completed_date, LabResult.created_at)
        compiled = str(expr.compile(dialect=postgresql.dialect()))
        assert "NULLS LAST" in compiled.upper()


class TestLegacyResultsGroupWithComponents:
    """A component-less ("legacy") LabResult is grouped and trended under the same
    name as the components of the same test, even when it was recorded under
    another name for it (#1425): a legacy "A1C" belongs with "Hemoglobin A1c".
    """

    @pytest.fixture
    def patient(self, db_session: Session, test_user):
        return patient_crud.create_for_user(
            db_session,
            user_id=test_user.id,
            patient_data=PatientCreate(
                first_name="Legacy",
                last_name="Group",
                birth_date=date(1985, 5, 5),
                gender="F",
                address="Group St",
            ),
        )

    @staticmethod
    def _legacy(db, patient, name, value, completed, unit="%"):
        return lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name=name,
                status="completed",
                completed_date=completed,
                value=value,
                unit=unit,
            ),
        )

    @staticmethod
    def _component(db, patient, name, value, completed, canonical=None, unit="%"):
        order = lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="Panel",
                status="completed",
                completed_date=completed,
            ),
        )
        return lab_test_component_crud.create(
            db,
            obj_in=LabTestComponentCreate(
                lab_result_id=order.id,
                test_name=name,
                canonical_test_name=canonical,
                value=value,
                unit=unit,
            ),
        )

    @staticmethod
    def _trend(db, patient, name, **kwargs):
        return lab_test_component_crud.get_by_patient_and_test_name(
            db, patient_id=patient.id, test_name=name, **kwargs
        )

    def test_legacy_variant_name_joins_the_canonical_trend(
        self, db_session: Session, patient
    ):
        self._component(
            db_session,
            patient,
            "Hemoglobin A1c",
            5.5,
            date(2024, 6, 1),
            canonical="Hemoglobin A1c",
        )
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, patient, "HbA1c", 6.4, date(2023, 1, 1))

        rows = self._trend(db_session, patient, "Hemoglobin A1c", unit="%")

        assert [r.value for r in rows] == [5.5, 6.1, 6.4]
        assert [getattr(r, "is_legacy", False) for r in rows] == [False, True, True]

    def test_legacy_result_is_still_found_by_its_own_recorded_name(
        self, db_session: Session, patient
    ):
        """Looking a trend up by the name the result was recorded under worked before
        names were matched to the library, and must keep working."""
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))

        rows = self._trend(db_session, patient, "A1C")

        assert [r.value for r in rows] == [6.1]

    def test_all_for_patient_groups_legacy_under_the_name_its_trend_uses(
        self, db_session: Session, patient
    ):
        """The name a legacy row is listed under (canonical or own name) is the
        name whose trend includes it - the cards and the trend cannot disagree."""
        self._component(
            db_session,
            patient,
            "Hemoglobin A1c",
            5.5,
            date(2024, 6, 1),
            canonical="Hemoglobin A1c",
        )
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, patient, "Zorblax Index", 3.0, date(2024, 2, 1))

        listed = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=patient.id
        )

        legacy = [r for r in listed if getattr(r, "is_legacy", False)]
        assert {r.test_name: r.canonical_test_name for r in legacy} == {
            "A1C": "Hemoglobin A1c",
            "Zorblax Index": None,
        }
        for row in legacy:
            trend_name = row.canonical_test_name or row.test_name
            assert row.id in [
                r.id for r in self._trend(db_session, patient, trend_name)
            ]

    def test_legacy_only_variant_name_is_grouped_by_library_match(
        self, db_session: Session, patient
    ):
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, patient, "HbA1c", 6.4, date(2023, 1, 1))

        rows = self._trend(db_session, patient, "Hemoglobin A1c", unit="%")

        assert [r.value for r in rows] == [6.1, 6.4]
        assert {r.canonical_test_name for r in rows} == {"Hemoglobin A1c"}

    def test_legacy_name_without_library_match_still_matches_its_own_name(
        self, db_session: Session, patient
    ):
        self._legacy(db_session, patient, "Zorblax Index", 3.0, date(2024, 2, 1))

        rows = self._trend(db_session, patient, "zorblax index,")

        assert [r.value for r in rows] == [3.0]
        assert rows[0].canonical_test_name is None

    def test_legacy_follows_same_named_component_without_canonical_name(
        self, db_session: Session, patient
    ):
        """A name typed without picking a library test has no canonical name even
        though the library knows it. A legacy result with that exact name keeps
        trending with those components instead of being moved to the library name."""
        self._component(db_session, patient, "A1C", 5.5, date(2024, 6, 1))
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))

        by_own_name = self._trend(db_session, patient, "A1C", unit="%")
        by_library_name = self._trend(db_session, patient, "Hemoglobin A1c", unit="%")

        assert [r.value for r in by_own_name] == [5.5, 6.1]
        assert by_library_name == []

    @pytest.mark.parametrize("blank_canonical", ["", "   "])
    def test_legacy_follows_same_named_component_with_blank_canonical_name(
        self, db_session: Session, patient, blank_canonical
    ):
        """A blank canonical name (processed with no match, or unlinked) also means
        "group by test_name"."""
        component = self._component(db_session, patient, "A1C", 5.5, date(2024, 6, 1))
        component.canonical_test_name = blank_canonical
        db_session.commit()
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))

        rows = self._trend(db_session, patient, "A1C", unit="%")

        assert [r.value for r in rows] == [5.5, 6.1]

    def test_other_patients_components_do_not_decide_the_grouping(
        self, db_session: Session, patient
    ):
        other = patient_crud.create_for_user(
            db_session,
            user_id=create_random_user(db_session)["user"].id,
            patient_data=PatientCreate(
                first_name="Other",
                last_name="Patient",
                birth_date=date(1990, 1, 1),
                gender="M",
                address="Other St",
            ),
        )
        self._component(db_session, other, "A1C", 5.0, date(2024, 6, 1))
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))

        rows = self._trend(db_session, patient, "Hemoglobin A1c", unit="%")

        assert [r.value for r in rows] == [6.1]

    def test_unit_and_date_filters_still_apply_to_variant_legacy_results(
        self, db_session: Session, patient
    ):
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, patient, "A1C", 6.4, date(2023, 1, 1))
        self._legacy(
            db_session, patient, "A1C", 42.0, date(2024, 1, 1), unit="mmol/mol"
        )

        in_percent = self._trend(db_session, patient, "Hemoglobin A1c", unit="%")
        in_2024 = self._trend(
            db_session,
            patient,
            "Hemoglobin A1c",
            date_from=date(2024, 1, 1),
            date_to=date(2024, 12, 31),
        )

        assert sorted(r.value for r in in_percent) == [6.1, 6.4]
        assert sorted(r.value for r in in_2024) == [6.1, 42.0]

    def test_limit_applies_after_matching_not_before(
        self, db_session: Session, patient
    ):
        """Newer legacy results of other tests must not use up the limit before the
        older matching one is found."""
        self._legacy(db_session, patient, "A1C", 6.1, date(2020, 1, 1))
        for month in (1, 2, 3):
            self._legacy(
                db_session, patient, "Zorblax Index", float(month), date(2024, month, 1)
            )

        rows = self._trend(db_session, patient, "Hemoglobin A1c", limit=2)

        assert [r.value for r in rows] == [6.1]

    def test_legacy_category_comes_from_the_library_entry(
        self, db_session: Session, patient
    ):
        """Without it, a series whose newest reading is a legacy one would be filed
        under "other" in the catalog."""
        self._legacy(db_session, patient, "A1C", 6.1, date(2024, 6, 1))
        self._legacy(db_session, patient, "Zorblax Index", 3.0, date(2024, 6, 1))

        listed = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=patient.id
        )

        by_name = {r.test_name: r for r in listed}
        library_category = canonical_test_matching.get_test_info("Hemoglobin A1c")[
            "category"
        ]
        assert library_category
        assert by_name["A1C"].category == library_category
        assert by_name["Zorblax Index"].category is None


class TestLegacyResultWithoutUnit:
    """A legacy result recorded without a unit is also in the trend of the unit its
    test is measured in, when that is unambiguous (#1425): its unit is unknown, not
    different. Otherwise it stays in the unit-less series only."""

    @pytest.fixture
    def patient(self, db_session: Session, test_user):
        return patient_crud.create_for_user(
            db_session,
            user_id=test_user.id,
            patient_data=PatientCreate(
                first_name="No",
                last_name="Unit",
                birth_date=date(1985, 5, 5),
                gender="F",
                address="Unit Street",
            ),
        )

    @staticmethod
    def _component(db, patient, value, completed, unit):
        order = lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="Lipid Panel",
                status="completed",
                completed_date=completed,
            ),
        )
        lab_test_component_crud.create(
            db,
            obj_in=LabTestComponentCreate(
                lab_result_id=order.id,
                test_name="HDL Cholesterol",
                canonical_test_name="HDL Cholesterol",
                value=value,
                unit=unit,
            ),
        )

    @staticmethod
    def _legacy(db, patient, value, completed, unit=None):
        return lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="HDL Cholesterol",
                status="completed",
                completed_date=completed,
                value=value,
                unit=unit,
            ),
        )

    @staticmethod
    def _values(db, patient, **kwargs):
        rows = lab_test_component_crud.get_by_patient_and_test_name(
            db, patient_id=patient.id, test_name="HDL Cholesterol", **kwargs
        )
        return sorted(r.value for r in rows)

    def test_joins_the_one_unit_the_test_is_measured_in(
        self, db_session: Session, patient
    ):
        self._component(db_session, patient, 55.0, date(2024, 6, 1), "mg/dL")
        self._legacy(db_session, patient, 48.0, date(2023, 1, 1))

        assert self._values(db_session, patient, unit="mg/dL") == [48.0, 55.0]
        assert self._values(db_session, patient, unit=" MG/DL ") == [48.0, 55.0]
        # still part of its own, unit-less series, and of the merged-units one
        assert self._values(db_session, patient, unit="") == [48.0]
        assert self._values(db_session, patient) == [48.0, 55.0]

    def test_does_not_join_a_different_unit(self, db_session: Session, patient):
        self._component(db_session, patient, 55.0, date(2024, 6, 1), "mg/dL")
        self._legacy(db_session, patient, 1.3, date(2023, 1, 1), "mmol/L")

        assert self._values(db_session, patient, unit="mg/dL") == [55.0]
        assert self._values(db_session, patient, unit="mmol/L") == [1.3]

    def test_ambiguous_when_the_test_has_two_units(self, db_session: Session, patient):
        self._component(db_session, patient, 55.0, date(2024, 6, 1), "mg/dL")
        self._component(db_session, patient, 1.4, date(2024, 7, 1), "mmol/L")
        self._legacy(db_session, patient, 48.0, date(2023, 1, 1))

        assert self._values(db_session, patient, unit="mg/dL") == [55.0]
        assert self._values(db_session, patient, unit="mmol/L") == [1.4]
        assert self._values(db_session, patient, unit="") == [48.0]

    def test_other_legacy_results_units_count_toward_ambiguity(
        self, db_session: Session, patient
    ):
        self._component(db_session, patient, 55.0, date(2024, 6, 1), "mg/dL")
        self._legacy(db_session, patient, 1.3, date(2023, 6, 1), "mmol/L")
        self._legacy(db_session, patient, 48.0, date(2023, 1, 1))

        assert self._values(db_session, patient, unit="mg/dL") == [55.0]

    def test_unit_comes_from_legacy_results_when_there_are_no_components(
        self, db_session: Session, patient
    ):
        self._legacy(db_session, patient, 48.0, date(2023, 1, 1))
        self._legacy(db_session, patient, 50.0, date(2023, 6, 1), "mg/dL")

        assert self._values(db_session, patient, unit="mg/dL") == [48.0, 50.0]

    def test_unit_is_found_even_when_the_date_range_leaves_its_readings_out(
        self, db_session: Session, patient
    ):
        self._component(db_session, patient, 55.0, date(2024, 6, 1), "mg/dL")
        self._legacy(db_session, patient, 48.0, date(2023, 1, 1))

        assert self._values(
            db_session, patient, unit="mg/dL", date_to=date(2023, 12, 31)
        ) == [48.0]

    def test_listing_keeps_the_unit_as_recorded(self, db_session: Session, patient):
        """The unit is only used to place the result in a trend; the result itself
        is still shown without one."""
        self._component(db_session, patient, 55.0, date(2024, 6, 1), "mg/dL")
        legacy = self._legacy(db_session, patient, 48.0, date(2023, 1, 1))

        listed = lab_test_component_crud.get_all_for_patient(
            db_session, patient_id=patient.id
        )

        row = next(r for r in listed if r.lab_result_id == legacy.id)
        assert row.unit is None

    @pytest.mark.parametrize("recorded", [None, "", "  ", "mg/dL", " MG/DL ", "mmol/L"])
    @pytest.mark.parametrize("wanted", [None, "", "  ", "mg/dl", " mg/dL ", "mmol/L"])
    def test_in_memory_unit_match_agrees_with_the_sql_filter(
        self, db_session: Session, patient, recorded, wanted
    ):
        """_unit_matches is used on legacy results already loaded; it must give the
        same answer as apply_unit_filter does on a query."""
        from app.models.labs import LabResult

        lab_result = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=patient.id, test_name="Unit Probe", status="completed"
            ),
        )
        db_session.query(LabResult).filter(LabResult.id == lab_result.id).update(
            {LabResult.unit: recorded}
        )
        db_session.commit()

        matched_in_sql = (
            apply_unit_filter(
                db_session.query(LabResult).filter(LabResult.id == lab_result.id),
                LabResult.unit,
                wanted,
            ).first()
            is not None
        )

        assert _unit_matches(recorded, wanted) is matched_in_sql


def test_component_catalog_trend_ignores_readings_without_status(
    db_session: Session, test_user
):
    """Catalog cards follow the trend panel's rule: no status, no say (#1428)."""
    patient = patient_crud.create_for_user(
        db_session,
        user_id=test_user.id,
        patient_data=PatientCreate(
            first_name="Trend",
            last_name="Tester",
            birth_date=date(1990, 1, 1),
            gender="F",
            address="Trend Road",
        ),
    )
    # Oldest first. Counted as abnormal, the two statusless newest readings
    # would make the card say "worsening".
    for day, status in enumerate(["normal"] * 4 + [None] * 2, start=1):
        lab = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="Culture",
                status="completed",
                completed_date=date(2026, 1, day),
            ),
        )
        component = lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab.id,
                test_name="Culture",
                result_type="qualitative",
                qualitative_value="negative",
            ),
        )
        component.status = status
    db_session.commit()

    result = lab_test_component_crud.get_component_catalog(
        db_session, patient_id=patient.id
    )

    assert result["items"][0].reading_count == 6
    assert result["items"][0].trend_direction == "stable"
