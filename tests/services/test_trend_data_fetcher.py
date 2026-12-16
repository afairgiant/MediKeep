"""
Tests for TrendDataFetcher service — specifically unit-scoped lab-test trends
used by the custom-reports feature. Ensures the same analyte recorded in
different units (e.g. Calcium mg/L vs mmol/L) is never merged into one series.
"""

from datetime import date

import pytest
from sqlalchemy.orm import Session

from app.crud.lab_result import lab_result as lab_result_crud
from app.crud.lab_test_component import lab_test_component as lab_test_component_crud
from app.crud.patient import patient as patient_crud
from app.schemas.lab_result import LabResultCreate
from app.schemas.lab_test_component import LabTestComponentCreate
from app.schemas.patient import PatientCreate
from app.services.trend_data_fetcher import TrendDataFetcher


@pytest.fixture
def test_patient(db_session: Session, test_user):
    return patient_crud.create_for_user(
        db_session,
        user_id=test_user.id,
        patient_data=PatientCreate(
            first_name="Trend",
            last_name="Fetcher",
            birth_date=date(1980, 1, 1),
            gender="F",
            address="Fetcher Lane",
        ),
    )


@pytest.fixture
def seeded_multi_unit(db_session: Session, test_patient):
    """Seed Calcium readings in two units across two lab results."""
    lab1 = lab_result_crud.create(
        db_session,
        obj_in=LabResultCreate(
            patient_id=test_patient.id,
            test_name="Chem A",
            test_category="blood work",
            status="completed",
            completed_date=date(2026, 1, 1),
        ),
    )
    lab2 = lab_result_crud.create(
        db_session,
        obj_in=LabResultCreate(
            patient_id=test_patient.id,
            test_name="Chem B",
            test_category="blood work",
            status="completed",
            completed_date=date(2026, 2, 1),
        ),
    )
    for lab_id, value, unit in [
        (lab1.id, 97.0, "mg/L"),
        (lab1.id, 2.43, "mmol/L"),
        (lab2.id, 100.0, "mg/L"),
        (lab2.id, 2.50, "mmol/L"),
    ]:
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=lab_id,
                test_name="Calcium",
                value=value,
                unit=unit,
            ),
        )
    return test_patient


class TestFetchLabTestTrend:
    def test_unit_filter_returns_only_matching_unit(
        self, db_session: Session, seeded_multi_unit
    ):
        fetcher = TrendDataFetcher(db_session)
        result = fetcher.fetch_lab_test_trend(
            patient_id=seeded_multi_unit.id,
            test_name="Calcium",
            unit="mg/L",
        )
        assert result["unit"] == "mg/L"
        assert sorted(result["values"]) == [97.0, 100.0]
        # Display name embeds the unit so PDF titles can distinguish series.
        assert "mg/L" in result["display_name"]
        assert result["statistics"]["count"] == 2

    def test_unit_filter_second_unit_independent(
        self, db_session: Session, seeded_multi_unit
    ):
        fetcher = TrendDataFetcher(db_session)
        result = fetcher.fetch_lab_test_trend(
            patient_id=seeded_multi_unit.id,
            test_name="Calcium",
            unit="mmol/L",
        )
        assert result["unit"] == "mmol/L"
        assert sorted(result["values"]) == [2.43, 2.50]

    def test_legacy_no_unit_merges_all(self, db_session: Session, seeded_multi_unit):
        """Passing unit=None preserves the pre-fix merged behavior for legacy
        template callers — rather than silently breaking saved reports."""
        fetcher = TrendDataFetcher(db_session)
        result = fetcher.fetch_lab_test_trend(
            patient_id=seeded_multi_unit.id,
            test_name="Calcium",
        )
        assert result["statistics"]["count"] == 4


class TestGetAvailableLabTestNames:
    def test_returns_one_entry_per_unit(self, db_session: Session, seeded_multi_unit):
        fetcher = TrendDataFetcher(db_session)
        available = fetcher.get_available_lab_test_names(
            patient_id=seeded_multi_unit.id
        )
        calciums = [a for a in available if a["test_name"].lower() == "calcium"]
        assert len(calciums) == 2
        units = {c["unit"] for c in calciums}
        assert units == {"mg/L", "mmol/L"}
        counts = {c["unit"]: c["count"] for c in calciums}
        assert counts["mg/L"] == 2
        assert counts["mmol/L"] == 2

    def test_casing_and_whitespace_variants_merge(
        self, db_session: Session, test_patient
    ):
        """`mg/dL`, ` mg/dl `, and `MG/DL` should all merge into one entry."""
        lab = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Chem C",
                test_category="blood work",
                status="completed",
                completed_date=date(2026, 3, 1),
            ),
        )
        for value, unit in [(90.0, "mg/dL"), (95.0, " mg/dl "), (100.0, "MG/DL")]:
            lab_test_component_crud.create(
                db_session,
                obj_in=LabTestComponentCreate(
                    lab_result_id=lab.id,
                    test_name="Glucose",
                    value=value,
                    unit=unit,
                ),
            )

        fetcher = TrendDataFetcher(db_session)
        available = fetcher.get_available_lab_test_names(patient_id=test_patient.id)
        glucose = [a for a in available if a["test_name"].lower() == "glucose"]
        assert len(glucose) == 1
        assert glucose[0]["count"] == 3


class TestCountLabTestRecords:
    def test_count_with_unit_filter(self, db_session: Session, seeded_multi_unit):
        fetcher = TrendDataFetcher(db_session)
        assert (
            fetcher.count_lab_test_records(
                patient_id=seeded_multi_unit.id,
                test_name="Calcium",
                unit="mg/L",
            )
            == 2
        )
        assert (
            fetcher.count_lab_test_records(
                patient_id=seeded_multi_unit.id,
                test_name="Calcium",
                unit="mmol/L",
            )
            == 2
        )

    def test_count_without_unit_is_legacy_total(
        self, db_session: Session, seeded_multi_unit
    ):
        fetcher = TrendDataFetcher(db_session)
        assert (
            fetcher.count_lab_test_records(
                patient_id=seeded_multi_unit.id,
                test_name="Calcium",
            )
            == 4
        )


class TestLegacyResultsInReportTrends:
    """Legacy (component-less) results count toward the report builder's test list
    and record counts the way they already do in the chart itself (#1425)."""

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
    def _linked_component(db, patient, value, completed):
        order = lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="Panel",
                status="completed",
                completed_date=completed,
            ),
        )
        lab_test_component_crud.create(
            db,
            obj_in=LabTestComponentCreate(
                lab_result_id=order.id,
                test_name="Hemoglobin A1c",
                canonical_test_name="Hemoglobin A1c",
                value=value,
                unit="%",
            ),
        )

    def test_legacy_variant_names_count_toward_the_canonical_entry(
        self, db_session: Session, test_patient
    ):
        self._linked_component(db_session, test_patient, 5.5, date(2024, 6, 1))
        self._legacy(db_session, test_patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, test_patient, "HbA1c", 6.4, date(2023, 1, 1))

        available = TrendDataFetcher(db_session).get_available_lab_test_names(
            test_patient.id
        )

        assert available == [{"test_name": "Hemoglobin A1c", "unit": "%", "count": 3}]

    def test_spellings_of_one_name_are_one_entry_counted_together(
        self, db_session: Session, test_patient
    ):
        """Two components whose names differ only in case are one trend, so they are
        one entry with their counts added, and a legacy result joins that count."""
        self._linked_component(db_session, test_patient, 5.5, date(2024, 6, 1))
        order = lab_result_crud.create(
            db_session,
            obj_in=LabResultCreate(
                patient_id=test_patient.id,
                test_name="Panel",
                status="completed",
                completed_date=date(2024, 7, 1),
            ),
        )
        lab_test_component_crud.create(
            db_session,
            obj_in=LabTestComponentCreate(
                lab_result_id=order.id,
                test_name="hemoglobin a1c",
                value=5.7,
                unit="%",
            ),
        )
        self._legacy(db_session, test_patient, "A1C", 6.1, date(2024, 1, 1))
        fetcher = TrendDataFetcher(db_session)

        available = fetcher.get_available_lab_test_names(test_patient.id)

        assert len(available) == 1
        assert available[0]["test_name"].lower() == "hemoglobin a1c"
        assert available[0]["count"] == 3
        assert available[0]["count"] == fetcher.count_lab_test_records(
            test_patient.id, available[0]["test_name"], unit="%"
        )

    def test_undated_legacy_result_is_left_out_of_statistics_picker_and_count(
        self, db_session: Session, test_patient
    ):
        """A legacy result with neither a completed nor a created date cannot be
        plotted. The statistics shown beside the chart, the picker count and the
        record count must not include a point the chart leaves out."""
        self._linked_component(db_session, test_patient, 5.0, date(2024, 1, 1))
        self._linked_component(db_session, test_patient, 7.0, date(2024, 6, 1))
        undated = self._legacy(db_session, test_patient, "A1C", 100.0, None)
        undated.created_at = None
        undated.updated_at = None
        db_session.commit()
        fetcher = TrendDataFetcher(db_session)

        plotted = fetcher.fetch_lab_test_trend(
            test_patient.id, "Hemoglobin A1c", unit="%"
        )
        available = fetcher.get_available_lab_test_names(test_patient.id)
        count = fetcher.count_lab_test_records(
            test_patient.id, "Hemoglobin A1c", unit="%"
        )

        assert plotted["values"] == [5.0, 7.0]
        stats = plotted["statistics"]
        assert (stats["count"], stats["average"], stats["max"]) == (2, 6.0, 7.0)
        assert [a["count"] for a in available] == [2]
        assert count == 2

    def test_canonical_names_differing_in_trailing_punctuation_are_one_trend(
        self, db_session: Session, test_patient
    ):
        """The picker merges these two canonical names into one entry, so selecting
        it must read both: the lookups ignore trailing punctuation the same way."""
        for canonical, month in [
            ("Hemoglobin A1c", 1),
            ("Hemoglobin A1c", 2),
            ("Hemoglobin A1c,", 3),
            ("Hemoglobin A1c,", 4),
        ]:
            order = lab_result_crud.create(
                db_session,
                obj_in=LabResultCreate(
                    patient_id=test_patient.id,
                    test_name="Panel",
                    status="completed",
                    completed_date=date(2024, month, 1),
                ),
            )
            lab_test_component_crud.create(
                db_session,
                obj_in=LabTestComponentCreate(
                    lab_result_id=order.id,
                    test_name="HbA1c",
                    canonical_test_name=canonical,
                    value=5.0 + month / 10,
                    unit="%",
                ),
            )
        fetcher = TrendDataFetcher(db_session)

        available = fetcher.get_available_lab_test_names(test_patient.id)

        assert len(available) == 1
        assert available[0]["count"] == 4
        name = available[0]["test_name"]
        assert fetcher.count_lab_test_records(test_patient.id, name, unit="%") == 4
        assert (
            len(fetcher.fetch_lab_test_trend(test_patient.id, name, unit="%")["values"])
            == 4
        )

    def test_count_ignores_trailing_punctuation_in_the_requested_name(
        self, db_session: Session, test_patient
    ):
        """The trend lookup ignores trailing punctuation in the requested name, so
        the count for the same name must too."""
        for month in (1, 2):
            order = lab_result_crud.create(
                db_session,
                obj_in=LabResultCreate(
                    patient_id=test_patient.id,
                    test_name="Panel",
                    status="completed",
                    completed_date=date(2024, month, 1),
                ),
            )
            lab_test_component_crud.create(
                db_session,
                obj_in=LabTestComponentCreate(
                    lab_result_id=order.id,
                    test_name="Zorblax Index",
                    value=float(month),
                    unit="u",
                ),
            )
        fetcher = TrendDataFetcher(db_session)

        count = fetcher.count_lab_test_records(
            test_patient.id, "Zorblax Index,", unit="u"
        )
        plotted = fetcher.fetch_lab_test_trend(
            test_patient.id, "Zorblax Index,", unit="u"
        )

        assert count == len(plotted["values"]) == 2

    def test_one_component_and_one_legacy_result_make_a_listed_test(
        self, db_session: Session, test_patient
    ):
        """A test needs two readings, and the second may be a legacy one."""
        self._linked_component(db_session, test_patient, 5.5, date(2024, 6, 1))
        self._legacy(db_session, test_patient, "A1C", 6.1, date(2024, 1, 1))

        available = TrendDataFetcher(db_session).get_available_lab_test_names(
            test_patient.id
        )

        assert [(a["test_name"], a["count"]) for a in available] == [
            ("Hemoglobin A1c", 2)
        ]

    def test_legacy_only_test_is_listed_with_its_unit(
        self, db_session: Session, test_patient
    ):
        self._legacy(
            db_session, test_patient, "Zorblax Index", 3.0, date(2024, 2, 1), "u"
        )
        self._legacy(
            db_session, test_patient, "Zorblax Index", 4.0, date(2024, 3, 1), "u"
        )
        self._legacy(
            db_session, test_patient, "Lonely Test", 1.0, date(2024, 3, 1), "u"
        )

        available = TrendDataFetcher(db_session).get_available_lab_test_names(
            test_patient.id
        )

        assert available == [{"test_name": "Zorblax Index", "unit": "u", "count": 2}]

    def test_legacy_result_without_a_value_is_not_listed(
        self, db_session: Session, test_patient
    ):
        for month in (1, 2):
            lab_result_crud.create(
                db_session,
                obj_in=LabResultCreate(
                    patient_id=test_patient.id,
                    test_name="Zorblax Index",
                    status="completed",
                    completed_date=date(2024, month, 1),
                    labs_result="abnormal",
                ),
            )

        assert (
            TrendDataFetcher(db_session).get_available_lab_test_names(test_patient.id)
            == []
        )

    def test_count_includes_legacy_results_the_chart_plots(
        self, db_session: Session, test_patient
    ):
        self._linked_component(db_session, test_patient, 5.5, date(2024, 6, 1))
        self._legacy(db_session, test_patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, test_patient, "HbA1c", 6.4, date(2023, 1, 1))
        fetcher = TrendDataFetcher(db_session)

        count = fetcher.count_lab_test_records(
            test_patient.id, "Hemoglobin A1c", unit="%"
        )
        plotted = fetcher.fetch_lab_test_trend(
            test_patient.id, "Hemoglobin A1c", unit="%"
        )

        assert count == 3
        assert count == len(plotted["values"])

    def test_count_applies_date_range_and_unit_to_legacy_results(
        self, db_session: Session, test_patient
    ):
        self._legacy(db_session, test_patient, "A1C", 6.1, date(2024, 1, 1))
        self._legacy(db_session, test_patient, "A1C", 6.4, date(2023, 1, 1))
        self._legacy(
            db_session, test_patient, "A1C", 42.0, date(2024, 1, 1), "mmol/mol"
        )
        fetcher = TrendDataFetcher(db_session)

        assert (
            fetcher.count_lab_test_records(
                test_patient.id,
                "Hemoglobin A1c",
                date_from=date(2024, 1, 1),
                date_to=date(2024, 12, 31),
                unit="%",
            )
            == 1
        )
        assert fetcher.count_lab_test_records(test_patient.id, "Hemoglobin A1c") == 3


class TestLegacyResultWithoutUnitInReportTrends:
    """A legacy result without a unit is listed and counted under the unit its test
    is measured in, the same as in the trend (#1425)."""

    @staticmethod
    def _seed(db, patient):
        order = lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="Lipid Panel",
                status="completed",
                completed_date=date(2024, 6, 1),
            ),
        )
        lab_test_component_crud.create(
            db,
            obj_in=LabTestComponentCreate(
                lab_result_id=order.id,
                test_name="HDL Cholesterol",
                canonical_test_name="HDL Cholesterol",
                value=55.0,
                unit="mg/dL",
            ),
        )
        lab_result_crud.create(
            db,
            obj_in=LabResultCreate(
                patient_id=patient.id,
                test_name="HDL Cholesterol",
                status="completed",
                completed_date=date(2023, 1, 1),
                value=48.0,
            ),
        )

    def test_listed_and_counted_under_the_tests_unit(
        self, db_session: Session, test_patient
    ):
        self._seed(db_session, test_patient)
        fetcher = TrendDataFetcher(db_session)

        available = fetcher.get_available_lab_test_names(test_patient.id)
        count = fetcher.count_lab_test_records(
            test_patient.id, "HDL Cholesterol", unit="mg/dL"
        )
        plotted = fetcher.fetch_lab_test_trend(
            test_patient.id, "HDL Cholesterol", unit="mg/dL"
        )

        assert available == [
            {"test_name": "HDL Cholesterol", "unit": "mg/dL", "count": 2}
        ]
        assert count == 2
        assert sorted(plotted["values"]) == [48.0, 55.0]
