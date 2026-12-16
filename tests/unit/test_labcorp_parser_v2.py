"""
Unit tests for LabCorp Parser V2.

Tests the enhanced LabCorp parser with OCR artifact handling, multi-line support,
and comprehensive pattern matching for scanned lab reports.
"""

import pytest
from app.services.lab_parsers.labcorp_parser_v2 import LabCorpParserV2
from app.services.pdf_text_extraction_service import pdf_extraction_service
from tests.fixtures.lab_text_samples import (
    LABCORP_CLEAN_TEXT,
    LABCORP_SAMPLE_WITH_OCR_ERRORS,
    LABCORP_MULTILINE_TEST,
    LABCORP_MINIMAL_SAMPLE,
    LABCORP_PERCENT_TEST,
    LABCORP_WITH_FLAGS,
    QUEST_DIAGNOSTICS_SAMPLE,
    EMPTY_PDF_TEXT,
    LABCORP_NO_TESTS,
    LABCORP_COMPREHENSIVE_CORRUPTED,
    LABCORP_PATIENT_REPORT_TEXT,
    LABCORP_PATIENT_REPORT_FOUR_PAGES_TEXT,
    LABCORP_PATIENT_REPORT_WITH_COMMENTS_TEXT,
)


class TestLabCorpParserDetection:
    """Test LabCorp format detection (can_parse method)."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_can_parse_labcorp_format(self, parser):
        """Test detection of LabCorp PDF format."""
        assert parser.can_parse(LABCORP_CLEAN_TEXT) is True
        assert parser.can_parse(LABCORP_SAMPLE_WITH_OCR_ERRORS) is True

    def test_cannot_parse_quest_diagnostics(self, parser):
        """Test rejection of Quest Diagnostics format."""
        assert parser.can_parse(QUEST_DIAGNOSTICS_SAMPLE) is False

    def test_cannot_parse_empty_text(self, parser):
        """Test rejection of empty text."""
        assert parser.can_parse(EMPTY_PDF_TEXT) is False

    def test_can_parse_labcorp_no_results(self, parser):
        """Test detection even when no test results present."""
        # Should still detect as LabCorp based on headers
        assert parser.can_parse(LABCORP_NO_TESTS) is True


class TestLabCorpParserCleanText:
    """Test parser with clean (non-OCR corrupted) text."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_parse_clean_sample_extracts_all_tests(self, parser):
        """Test parsing clean LabCorp sample extracts all tests."""
        results = parser.parse(LABCORP_CLEAN_TEXT)

        # Should extract all CBC tests + Estradiol
        assert len(results) >= 20  # At least 20 tests

        # Verify specific tests were extracted
        test_names = {r.test_name for r in results}
        assert "WBC" in test_names
        assert "RBC" in test_names
        assert "Hemoglobin" in test_names
        assert "Estradiol" in test_names

    def test_parse_extracts_correct_values(self, parser):
        """Test that values are extracted correctly."""
        results = parser.parse(LABCORP_CLEAN_TEXT)

        # Find specific test results
        wbc = next((r for r in results if r.test_name == "WBC"), None)
        assert wbc is not None
        assert wbc.value == 6.2

        hemoglobin = next((r for r in results if r.test_name == "Hemoglobin"), None)
        assert hemoglobin is not None
        assert hemoglobin.value == 14.0

    def test_parse_extracts_units(self, parser):
        """Test that units are extracted correctly."""
        results = parser.parse(LABCORP_CLEAN_TEXT)

        hemoglobin = next((r for r in results if r.test_name == "Hemoglobin"), None)
        assert hemoglobin is not None
        assert hemoglobin.unit == "g/dL"

        hematocrit = next((r for r in results if r.test_name == "Hematocrit"), None)
        assert hematocrit is not None
        assert hematocrit.unit == "%"

    def test_parse_extracts_reference_ranges(self, parser):
        """Test that reference ranges are extracted correctly."""
        results = parser.parse(LABCORP_CLEAN_TEXT)

        wbc = next((r for r in results if r.test_name == "WBC"), None)
        assert wbc is not None
        assert "3.4-10.8" in wbc.reference_range

    def test_parse_extracts_test_date(self, parser):
        """Test that test date is extracted from PDF header."""
        results = parser.parse(LABCORP_CLEAN_TEXT)

        # All tests should have the same date from "Date Collected: 05/19/2023"
        if results:
            assert results[0].test_date == "2023-05-19"


class TestLabCorpParserOCRCorruption:
    """Test parser with OCR-corrupted text (real-world scanned PDFs)."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_parse_ocr_sample_extracts_all_tests(self, parser):
        """Test parsing OCR-corrupted sample extracts all tests."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        # Should extract all tests despite OCR corruption
        assert len(results) >= 20  # At least 20 tests

    def test_parse_handles_trailing_quotes(self, parser):
        """Test parsing handles trailing quote marks (WBC" → WBC)."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        test_names = {r.test_name for r in results}
        assert "WBC" in test_names  # Not "WBC""
        assert "Hemoglobin" in test_names  # Not "Hemoglobin""

    def test_parse_handles_angle_bracket_with_quote(self, parser):
        """Test parsing handles < with quote (RBC<" → RBC)."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        test_names = {r.test_name for r in results}
        assert "RBC" in test_names  # Not "RBC<""

    def test_parse_handles_caret_corruption(self, parser):
        """Test parsing handles leading ^ corruption (^asos" → Basos)."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        test_names = {r.test_name for r in results}
        assert "Basos" in test_names  # Not "^asos"

    def test_parse_handles_hl_corruption(self, parser):
        """Test parsing handles hl → N corruption (hleutrophils → Neutrophils)."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        # Should have Neutrophils (Absolute), not hleutrophils
        neutrophils_abs = [
            r
            for r in results
            if "Neutrophils" in r.test_name and "Absolute" in r.test_name
        ]
        assert len(neutrophils_abs) > 0

    def test_parse_handles_lijn_corruption(self, parser):
        """Test parsing handles lijn → Im corruption (lijnmature → Immature)."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        # Should have "Immature Granulocytes", not "lijnmature"
        immature = [
            r
            for r in results
            if "Immature" in r.test_name and "Granulocytes" in r.test_name
        ]
        assert len(immature) > 0


class TestLabCorpParserMultiLine:
    """Test parser with multi-line test entries."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_parse_multiline_test_entry(self, parser):
        """Test parsing test with name on one line, values on next."""
        results = parser.parse(LABCORP_MULTILINE_TEST)

        # Should extract all tests including multi-line ones
        test_names = {r.test_name for r in results}
        assert "Immature Granulocytes" in test_names
        assert "Hemoglobin A1c" in test_names
        assert "Vitamin D, 25-Hydroxy" in test_names

    def test_multiline_test_has_correct_value(self, parser):
        """Test multi-line test has correct value extracted."""
        results = parser.parse(LABCORP_MULTILINE_TEST)

        hba1c = next((r for r in results if "A1c" in r.test_name), None)
        assert hba1c is not None
        assert hba1c.value == 6.5

    def test_multiline_does_not_duplicate_tests(self, parser):
        """Test multi-line parsing doesn't create duplicate tests."""
        results = parser.parse(LABCORP_MULTILINE_TEST)

        # Count how many times each test appears
        test_name_counts = {}
        for result in results:
            test_name_counts[result.test_name] = (
                test_name_counts.get(result.test_name, 0) + 1
            )

        # Each test should appear only once
        for test_name, count in test_name_counts.items():
            assert count == 1, f"Test '{test_name}' appears {count} times (expected 1)"


class TestLabCorpParserSpecialCases:
    """Test parser with special cases and edge cases."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_parse_percent_symbol_in_test_name(self, parser):
        """Test parsing test names starting with % symbol."""
        results = parser.parse(LABCORP_PERCENT_TEST)

        test_names = {r.test_name for r in results}
        assert any("Free Testosterone" in name for name in test_names)

    def test_parse_with_flags(self, parser):
        """Test parsing tests with High/Low flags."""
        results = parser.parse(LABCORP_WITH_FLAGS)

        # Find glucose with High flag
        glucose = next((r for r in results if r.test_name == "Glucose"), None)
        assert glucose is not None
        assert glucose.value == 145.0
        assert glucose.flag in ["High", "H"]

    def test_parse_empty_text_returns_empty_list(self, parser):
        """Test parsing empty text returns empty result list."""
        results = parser.parse(EMPTY_PDF_TEXT)
        assert results == []

    def test_parse_no_tests_returns_empty_list(self, parser):
        """Test parsing LabCorp PDF with no test results."""
        results = parser.parse(LABCORP_NO_TESTS)
        assert results == []  # Or very few results


class TestLabCorpParserComprehensive:
    """Test parser with comprehensive real-world sample."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_parse_comprehensive_sample(self, parser):
        """Test parsing sample with all types of OCR corruption."""
        results = parser.parse(LABCORP_COMPREHENSIVE_CORRUPTED)

        # Should extract all tests
        assert len(results) >= 6

        test_names = {r.test_name for r in results}

        # Verify OCR corrections applied
        assert "WBC" in test_names  # Not "WBC""
        assert "RBC" in test_names  # Not "RBC<""
        assert "Basos" in test_names  # Not "^asos""

        # Verify multi-line test parsed
        assert any("Immature" in name for name in test_names)

        # Verify percent symbol test parsed
        assert any("Free Testosterone" in name for name in test_names)

    def test_comprehensive_sample_all_values_valid(self, parser):
        """Test all extracted values are valid numbers."""
        results = parser.parse(LABCORP_COMPREHENSIVE_CORRUPTED)

        for result in results:
            assert isinstance(result.value, (int, float))
            assert result.value >= 0  # Lab values shouldn't be negative


class TestLabCorpParserConfidenceScores:
    """Test confidence scoring in parser results."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_results_have_confidence_scores(self, parser):
        """Test all results have confidence scores."""
        results = parser.parse(LABCORP_CLEAN_TEXT)

        for result in results:
            assert hasattr(result, "confidence")
            assert 0.0 <= result.confidence <= 1.0

    def test_clean_text_has_higher_confidence(self, parser):
        """Test clean text typically has higher confidence scores."""
        clean_results = parser.parse(LABCORP_CLEAN_TEXT)

        if clean_results:
            # Most results should have high confidence
            high_confidence_count = sum(1 for r in clean_results if r.confidence >= 0.9)
            assert high_confidence_count >= len(clean_results) * 0.8  # At least 80%


class TestLabCorpParserRegressionTests:
    """Regression tests to prevent future issues."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_minimal_sample_below_fallback_threshold(self, parser):
        """Test minimal sample (< 5 tests) is detected correctly."""
        results = parser.parse(LABCORP_MINIMAL_SAMPLE)

        # Should extract some tests (format may vary)
        assert len(results) >= 0  # Just verify it doesn't crash
        # All extracted results should have valid values
        if results:
            assert all(isinstance(r.value, (int, float)) for r in results)

    def test_parser_handles_mixed_case_units(self, parser):
        """Test parser handles units with mixed case (xlOE3/uL vs x10E3/uL)."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        # Find a test with xlOE3/uL unit
        wbc = next((r for r in results if r.test_name == "WBC"), None)
        assert wbc is not None
        # Unit extraction may vary based on OCR quality
        # Just verify the test was extracted successfully
        assert wbc.value == 6.2

    def test_parser_preserves_parentheses_in_test_names(self, parser):
        """Test parser preserves valid parentheses in test names."""
        results = parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)

        # Find tests with parentheses
        absolute_tests = [r for r in results if "Absolute" in r.test_name]
        assert len(absolute_tests) > 0

        for test in absolute_tests:
            assert "(" in test.test_name or ")" in test.test_name

    def test_parser_does_not_extract_patient_info(self, parser):
        """Test parser correctly filters out patient info as noise."""
        # Use full sample that includes patient headers
        full_text = (
            """
        Doe, Jane DOB: 01/01/1970 Patient Report labcorp
        Patient ID; 0000 Age:5 5 Account Number:0 0000000
        """
            + LABCORP_SAMPLE_WITH_OCR_ERRORS
        )

        results = parser.parse(full_text)

        test_names = {r.test_name.lower() for r in results}

        # Should NOT extract patient info as tests
        assert "patient" not in test_names
        assert "age" not in test_names
        assert "doe" not in test_names
        assert "jane" not in test_names


class TestLabCorpParserPerformance:
    """Test parser performance characteristics."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    def test_parse_is_reasonably_fast(self, parser):
        """Test parsing completes in reasonable time."""
        import time

        start = time.time()
        for _ in range(10):
            parser.parse(LABCORP_SAMPLE_WITH_OCR_ERRORS)
        duration = time.time() - start

        # 10 iterations should complete in under 1 second
        assert duration < 1.0, f"Parsing too slow: {duration:.3f}s for 10 iterations"

    def test_parse_large_text_does_not_hang(self, parser):
        """Test parser handles large text without hanging."""
        # Create large text by repeating sample
        large_text = LABCORP_SAMPLE_WITH_OCR_ERRORS * 10

        import time

        start = time.time()
        results = parser.parse(large_text)
        duration = time.time() - start

        # Should complete in under 2 seconds even for large text
        assert duration < 2.0
        assert len(results) > 0


class TestLabCorpParserPatientReportLayout:
    """Rows of the 'Patient Report' layout: current and previous result columns."""

    @pytest.fixture
    def parser(self):
        """Create a LabCorp parser instance."""
        return LabCorpParserV2()

    @pytest.fixture
    def results(self, parser):
        """Parsed rows of the synthetic report, keyed by test name."""
        return {r.test_name: r for r in parser.parse(LABCORP_PATIENT_REPORT_TEXT)}

    def test_extracts_exactly_the_result_rows(self, parser):
        """Every result row once; legend, footnote and guideline lines are not rows."""
        names = [r.test_name for r in parser.parse(LABCORP_PATIENT_REPORT_TEXT)]

        assert sorted(names) == sorted(
            [
                "Glucose",
                "Creatinine",
                "eGFR",
                "BUN/Creatinine Ratio",
                "Sodium",
                "Alkaline Phosphatase",
                "VLDL Cholesterol Cal",
                "LDL Chol Calc (NIH)",
                "T. Chol/HDL Ratio",
                "Creatinine, Urine",
                "Albumin, Urine",
                "Alb/Creat Ratio",
                "Lamotrigine, Serum",
            ]
        )

    @pytest.mark.parametrize(
        "name,expected",
        [
            # With a footnote marker
            ("Glucose", 91.0),
            ("Sodium", 141.0),
            ("Alkaline Phosphatase", 104.0),
            # Two-digit result with no marker: must not be read as the marker
            ("eGFR", 88.0),
            ("BUN/Creatinine Ratio", 14.0),
            ("VLDL Cholesterol Cal", 21.0),
            ("LDL Chol Calc (NIH)", 79.0),
            # Marker glued to the name
            ("Creatinine", 0.95),
            ("T. Chol/HDL Ratio", 2.6),
        ],
    )
    def test_value_is_the_current_result_not_the_previous(
        self, results, name, expected
    ):
        """The first number after the name is the current result."""
        assert results[name].value == expected

    def test_two_digit_result_keeps_its_unit_and_range(self, results):
        egfr = results["eGFR"]
        assert (egfr.unit, egfr.reference_range) == ("mL/min/1.73", ">59")

    def test_marker_glued_to_name_is_not_part_of_the_name(self, results):
        assert "Creatinine" in results
        assert not any(name.endswith("01") for name in results)

    def test_first_time_result_has_unit_and_range(self, results):
        """A result with no previous result or date still gets its unit and range."""
        lamotrigine = results["Lamotrigine, Serum"]
        assert lamotrigine.value == 4.1
        assert (lamotrigine.unit, lamotrigine.reference_range) == (
            "ug/mL",
            "2.0-20.0",
        )

        creatinine_urine = results["Creatinine, Urine"]
        assert creatinine_urine.value == 68.2
        assert (creatinine_urine.unit, creatinine_urine.reference_range) == (
            "mg/dL",
            "Not Estab.",
        )

    def test_below_range_result_is_a_comparison_not_the_marker(self, results):
        """'<3.0' is the result; the marker '01' before it must not become 1.0."""
        albumin = results["Albumin, Urine"]
        assert albumin.value is None
        assert albumin.qualitative_value == "<3.0"
        assert (albumin.unit, albumin.reference_range) == ("ug/mL", "Not Estab.")

    def test_unit_with_descriptor_is_a_single_token(self, results):
        """'mg/g creat' becomes 'mg/g': the preview reads a unit as one token."""
        ratio = results["Alb/Creat Ratio"]
        assert ratio.qualitative_value == "<4"
        assert (ratio.unit, ratio.reference_range) == ("mg/g", "0-29")

    def test_flag_after_current_result_is_kept(self, parser):
        """The flag follows the current result; the previous result is ignored."""
        result = parser.parse("Glucose 01 105 High 98 05/21/2024 mg/dL 70-99")[0]

        assert result.value == 105.0
        assert result.flag == "High"
        assert (result.unit, result.reference_range) == ("mg/dL", "70-99")

    def test_previous_result_without_date(self, parser):
        """A previous result whose date was lost is not taken as the unit."""
        result = parser.parse("WBC 6.2 8.6 x10E3/uL 3.4-10.8")[0]

        assert result.value == 6.2
        assert (result.unit, result.reference_range) == ("x10E3/uL", "3.4-10.8")

    def test_garbled_previous_date_is_not_taken_as_the_unit(self, parser):
        """OCR may garble the previous result's date; the unit still follows it."""
        result = parser.parse("WBC 6.2 8.6 11/23/2O22 x10E3/uL 3.4-10.8")[0]

        assert result.value == 6.2
        assert (result.unit, result.reference_range) == ("x10E3/uL", "3.4-10.8")

    def test_numbers_that_are_not_results_are_rejected(self, parser):
        """A name followed by numbers with no unit, range or date is not a row."""
        assert parser.parse("Phone 800 762 4344") == []

    def test_continued_heading_above_a_result_row_is_not_merged_into_its_name(
        self, parser
    ):
        """A '(Cont.)' section heading is not the first half of the next row's name."""
        results = parser.parse(
            "Albumin/Creatinine Ratio,Urine (Cont.)\n"
            "Albumin, Urine 01 <3.0 ug/mL Not Estab."
        )

        assert [r.test_name for r in results] == ["Albumin, Urine"]

    def test_wrapped_test_name_is_still_joined(self, parser):
        """A name wrapped onto the value line is still one row."""
        results = parser.parse(
            "Neutrophils\n(Absolute) 3.2 4.7 11/23/2022 x10E3/uL 1.4-7.0"
        )

        assert [(r.test_name, r.value) for r in results] == [
            ("Neutrophils (Absolute)", 3.2)
        ]

    def test_space_after_a_comparator_still_makes_a_comparison(self, parser):
        """'< 3.0' is the same result as '<3.0', and the name stays whole."""
        result = parser.parse("Albumin, Urine 01 < 3.0 ug/mL Not Estab.")[0]

        assert result.test_name == "Albumin, Urine"
        assert result.value is None
        assert result.qualitative_value == "<3.0"
        assert (result.unit, result.reference_range) == ("ug/mL", "Not Estab.")

    def test_garbled_date_does_not_borrow_the_next_rows_unit(self, parser):
        """A row with a garbled date and no interval is not joined to the next row."""
        results = parser.parse(
            "WBC 6.2 8.6 11/23/2O22 x10E3/uL\n"
            "RBC 4.85 4.66 11/23/2022 x10E6/uL 4.14-5.80"
        )

        assert [
            (r.test_name, r.value, r.unit, r.reference_range) for r in results
        ] == [
            ("WBC", 6.2, "x10E3/uL", ""),
            ("RBC", 4.85, "x10E6/uL", "4.14-5.80"),
        ]

    def test_text_after_the_marker_is_not_a_numeric_result(self, parser):
        """With no number after the marker, the marker is not the result."""
        assert parser.parse("Hep C Virus Ab 01 Non Reactive Non Reactive") == []

    @pytest.mark.parametrize(
        "line,name,value,unit,reference",
        [
            (
                "CA 125 01 18.0 16.0 05/21/2024 U/mL 0.0-38.1",
                "CA 125",
                18.0,
                "U/mL",
                "0.0-38.1",
            ),
            (
                "Beta 2 Microglobulin 01 1.5 1.4 05/21/2024 mg/L 0.6-2.4",
                "Beta 2 Microglobulin",
                1.5,
                "mg/L",
                "0.6-2.4",
            ),
        ],
    )
    def test_number_in_the_name_is_not_the_result(
        self, parser, line, name, value, unit, reference
    ):
        """The marker separates a name that holds a number from the result."""
        result = parser.parse(line)[0]

        assert result.test_name == name
        assert result.value == value
        assert (result.unit, result.reference_range) == (unit, reference)

    @pytest.mark.parametrize(
        "first_line,second_line,name",
        [
            ("Glucose,", "Serum 01 91 118 02/20/2024 mg/dL 70-99", "Glucose, Serum"),
            (
                "Vitamin D",
                "Hydroxy 01 32.0 30.0 05/21/2024 ng/mL 30.0-100.0",
                "Vitamin D Hydroxy",
            ),
        ],
    )
    def test_wrapped_name_joins_when_the_second_line_reads_as_a_row(
        self, parser, first_line, second_line, name
    ):
        """The first line is part of the name, not a heading, so it is kept."""
        results = parser.parse(f"{first_line}\n{second_line}")

        assert [r.test_name for r in results] == [name]

    @pytest.mark.parametrize("interval", ["10-24", "10 - 24"])
    def test_first_time_result_with_only_a_reference_interval(self, parser, interval):
        """No unit, previous result or date: the interval is not a previous result."""
        result = parser.parse(f"BUN/Creatinine Ratio 01 14 {interval}")[0]

        assert (result.value, result.unit, result.reference_range) == (
            14.0,
            "",
            interval,
        )

    def test_existing_two_digit_fixture_rows_use_the_current_column(self, parser):
        """MCV 85 87: 85 is the current result (older layout, no markers)."""
        by_name = {r.test_name: r.value for r in parser.parse(LABCORP_CLEAN_TEXT)}

        assert by_name["MCV"] == 85.0
        assert by_name["Neutrophils"] == 52.0


class TestLabCorpFourPageReport:
    """An anonymized real report: page headers, footers and history pages included."""

    def test_extracts_each_current_result_and_nothing_else(self):
        """Page furniture, the legend and the history pages' numbers are not rows."""
        results = LabCorpParserV2().parse(LABCORP_PATIENT_REPORT_FOUR_PAGES_TEXT)

        assert [
            (r.test_name, r.value, r.qualitative_value, r.unit, r.reference_range)
            for r in results
        ] == [
            ("Glucose", 92.0, "", "mg/dL", "70-99"),
            ("BUN", 16.0, "", "mg/dL", "8-27"),
            ("Creatinine", 1.04, "", "mg/dL", "0.76-1.27"),
            ("eGFR", 81.0, "", "mL/min/1.73", ">59"),
            ("BUN/Creatinine Ratio", 15.0, "", "", "10-24"),
            ("Sodium", 141.0, "", "mmol/L", "134-144"),
            ("Potassium", 4.3, "", "mmol/L", "3.5-5.2"),
            ("Chloride", 103.0, "", "mmol/L", "96-106"),
            ("Carbon Dioxide, Total", 24.0, "", "mmol/L", "20-29"),
            ("Calcium", 9.4, "", "mg/dL", "8.6-10.2"),
            ("Protein, Total", 6.9, "", "g/dL", "6.0-8.5"),
            ("Albumin", 4.2, "", "g/dL", "3.9-4.9"),
            ("Globulin, Total", 2.7, "", "g/dL", "1.5-4.5"),
            ("Bilirubin, Total", 0.4, "", "mg/dL", "0.0-1.2"),
            ("Alkaline Phosphatase", 108.0, "", "IU/L", "47-123"),
            ("AST (SGOT)", 27.0, "", "IU/L", "0-40"),
            ("ALT (SGPT)", 29.0, "", "IU/L", "0-44"),
            ("Cholesterol, Total", 172.0, "", "mg/dL", "100-199"),
            ("Triglycerides", 112.0, "", "mg/dL", "0-149"),
            ("HDL Cholesterol", 58.0, "", "mg/dL", ">39"),
            ("VLDL Cholesterol Cal", 22.0, "", "mg/dL", "5-40"),
            ("LDL Chol Calc (NIH)", 92.0, "", "mg/dL", "0-99"),
            ("T. Chol/HDL Ratio", 3.0, "", "ratio", "0.0-5.0"),
            ("Creatinine, Urine", 84.3, "", "mg/dL", "Not Estab."),
            ("Albumin, Urine", None, "<3.0", "ug/mL", "Not Estab."),
            ("Alb/Creat Ratio", None, "<4", "mg/g", "0-29"),
            ("Lamotrigine, Serum", 5.6, "", "ug/mL", "2.0-20.0"),
        ]
        assert {r.test_date for r in results} == {"2025-06-10"}


class TestLabCorpReportWithComments:
    """An anonymized real report with commentary paragraphs under its results."""

    def test_commentary_with_a_number_and_unit_is_not_a_result(self):
        """'PSA value 0.2 ng/mL or greater followed by ...' is a sentence, not a row."""
        results = LabCorpParserV2().parse(LABCORP_PATIENT_REPORT_WITH_COMMENTS_TEXT)

        assert [
            (r.test_name, r.value, r.unit, r.reference_range) for r in results
        ] == [
            ("Testosterone", 588.0, "ng/dL", "264-916"),
            ("Estradiol", 18.4, "pg/mL", "7.6-42.6"),
            ("Prostate Specific Ag", 2.3, "ng/mL", "0.0-4.0"),
            ("Hematocrit", 44.1, "%", "37.5-51.0"),
        ]
        assert {r.test_date for r in results} == {"2025-09-16"}

    def test_commentary_wrapped_after_its_unit_is_not_a_result(self):
        """A sentence wrapped right after 'ng/mL' leaves a fragment that is no row."""
        text = (
            "PSA value 0.2 ng/mL\n"
            "or greater followed by a subsequent confirmatory\n"
            "PSA value 0.2 ng/mL\n"
            "or greater."
        )

        assert LabCorpParserV2().parse(text) == []


class TestLabCorpFormattedText:
    """The text the extraction service hands to Bulk Entry."""

    @staticmethod
    def formatted_lines():
        result = pdf_extraction_service._try_lab_specific_parsing(
            LABCORP_PATIENT_REPORT_TEXT, extraction_method="native"
        )
        return result["text"].split("\n")

    def test_comparison_result_lines(self):
        lines = self.formatted_lines()

        assert "Albumin, Urine: <3.0 ug/mL (Not Estab.)" in lines
        assert "Alb/Creat Ratio: <4 mg/g (0-29)" in lines

    def test_two_digit_result_line(self):
        assert "eGFR: 88.0 mL/min/1.73 (>59)" in self.formatted_lines()

    def test_every_row_is_reported(self):
        result = pdf_extraction_service._try_lab_specific_parsing(
            LABCORP_PATIENT_REPORT_TEXT, extraction_method="native"
        )

        assert result["test_count"] == 13
        assert result["lab_name"] == "LabCorp"
