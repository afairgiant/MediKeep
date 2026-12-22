"""
Tests for Canonical Test Matching Service.
"""

import logging
from unittest.mock import patch

import pytest

from app.services.canonical_test_matching import (
    CanonicalTestMatchingService,
    canonical_test_matching,
)


class TestCanonicalTestMatchingService:
    """Test canonical test name matching service."""

    @pytest.fixture
    def matching_service(self):
        """Create a fresh instance of the matching service."""
        return CanonicalTestMatchingService()

    def test_service_initialization(self, matching_service):
        """Test that the service initializes with the test library."""
        assert matching_service is not None
        assert len(matching_service.test_library) > 0
        assert isinstance(matching_service.test_library, list)

    def test_singleton_instance(self):
        """Test that canonical_test_matching is a singleton instance."""
        assert canonical_test_matching is not None
        assert isinstance(canonical_test_matching, CanonicalTestMatchingService)

    # Test exact matches on canonical test_name
    def test_exact_match_canonical_name(self, matching_service):
        """Test exact match on canonical test name."""
        result = matching_service.find_canonical_match("White Blood Cell Count")
        assert result == "White Blood Cell Count"

    def test_exact_match_canonical_name_case_insensitive(self, matching_service):
        """Test exact match is case-insensitive."""
        result = matching_service.find_canonical_match("WHITE BLOOD CELL COUNT")
        assert result == "White Blood Cell Count"

        result = matching_service.find_canonical_match("white blood cell count")
        assert result == "White Blood Cell Count"

    # Test exact matches on abbreviation
    def test_exact_match_abbreviation(self, matching_service):
        """Test exact match on abbreviation."""
        result = matching_service.find_canonical_match("WBC")
        assert result == "White Blood Cell Count"

        result = matching_service.find_canonical_match("HGB")
        assert result == "Hemoglobin"

        result = matching_service.find_canonical_match("TSH")
        assert result == "Thyroid Stimulating Hormone"

    def test_exact_match_abbreviation_case_insensitive(self, matching_service):
        """Test abbreviation matching is case-insensitive."""
        result = matching_service.find_canonical_match("wbc")
        assert result == "White Blood Cell Count"

        result = matching_service.find_canonical_match("Wbc")
        assert result == "White Blood Cell Count"

    # Test exact matches on common_names
    def test_exact_match_common_name(self, matching_service):
        """Test exact match on common name."""
        result = matching_service.find_canonical_match("White Blood Cells")
        assert result == "White Blood Cell Count"

        result = matching_service.find_canonical_match("Leukocytes")
        assert result == "White Blood Cell Count"

    def test_exact_match_common_name_case_insensitive(self, matching_service):
        """Test common name matching is case-insensitive."""
        result = matching_service.find_canonical_match("RED BLOOD CELLS")
        assert result == "Red Blood Cell Count"

        result = matching_service.find_canonical_match("erythrocytes")
        assert result == "Red Blood Cell Count"

    # Test testosterone variations (complex test case)
    def test_testosterone_total_variations(self, matching_service):
        """Test various testosterone naming conventions."""
        testosterone_variations = [
            "Testosterone",
            "Total Testosterone",
            "Testosterone, Total",
            "Testosterone Total",
            "Testosterone, Total, LC/MS",
            "Testosterone, Total, LC/MS A",
            "Testosterone, Total, MS",
            "Testosterone,Total",
            "TESTOSTERONE, TOTAL",
            "TESTOSTERONE,TOTAL",
            "Testosterone, Serum",
            "Serum Testosterone",
        ]

        for variation in testosterone_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "Testosterone", f"Failed to match: {variation}"

    def test_testosterone_free_variations(self, matching_service):
        """Test various free testosterone naming conventions."""
        free_testosterone_variations = [
            "Testosterone Free",
            "Free Testosterone",
            "Testosterone, Free",
            "Testosterone,Free",
            "Free Testosterone (Direct)",
            "Testosterone Free (Direct)",
            "Testosterone, Free, Direct",
            "Free Test",
            "TESTOSTERONE, FREE",
            "TESTOSTERONE,FREE",
            "FREE TESTOSTERONE",
        ]

        for variation in free_testosterone_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "Testosterone Free", f"Failed to match: {variation}"

    # Test cholesterol variations
    def test_cholesterol_variations(self, matching_service):
        """Test various cholesterol naming conventions."""
        total_chol_variations = [
            "Cholesterol",
            "Total Chol",
            "CHOLESTEROL, TOTAL",
            "Cholesterol Total",
        ]

        for variation in total_chol_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "Total Cholesterol", f"Failed to match: {variation}"

    def test_ldl_variations(self, matching_service):
        """Test LDL cholesterol variations."""
        ldl_variations = [
            "LDL",
            "LDL-C",
            "Bad Cholesterol",
            "LDL-CHOLESTEROL",
            "LDL Calculated",
        ]

        for variation in ldl_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "LDL Cholesterol", f"Failed to match: {variation}"

    def test_hdl_variations(self, matching_service):
        """Test HDL cholesterol variations."""
        hdl_variations = [
            "HDL",
            "HDL-C",
            "Good Cholesterol",
            "HDL CHOLESTEROL",
        ]

        for variation in hdl_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "HDL Cholesterol", f"Failed to match: {variation}"

    # Test differential count variations
    def test_lymphocyte_variations(self, matching_service):
        """Test lymphocyte naming variations."""
        result = matching_service.find_canonical_match("Lymphs")
        assert result == "Lymphocytes"

        result = matching_service.find_canonical_match("Lymphocytes")
        assert result == "Lymphocytes"

    def test_absolute_lymphocyte_variations(self, matching_service):
        """Test absolute lymphocyte variations."""
        absolute_lymph_variations = [
            "Absolute Lymphocytes",
            "ALC",
            "Lymphs (Absolute)",
            "Lymphs(Absolute)",
        ]

        for variation in absolute_lymph_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "Lymphocytes (Absolute)", f"Failed to match: {variation}"

    # Test input normalization
    def test_normalize_input_whitespace(self, matching_service):
        """Test that input normalization handles whitespace."""
        result = matching_service.find_canonical_match("  WBC  ")
        assert result == "White Blood Cell Count"

        result = matching_service.find_canonical_match("\tHemoglobin\n")
        assert result == "Hemoglobin"

    def test_normalize_input_trailing_punctuation(self, matching_service):
        """Test that trailing punctuation is removed."""
        result = matching_service.find_canonical_match("Hemoglobin,")
        assert result == "Hemoglobin"

        result = matching_service.find_canonical_match("Glucose;")
        assert result == "Glucose"

        result = matching_service.find_canonical_match("Cholesterol:")
        assert result == "Total Cholesterol"

    # Test no match scenarios
    def test_no_match_unknown_test(self, matching_service):
        """Test that unknown tests return None."""
        result = matching_service.find_canonical_match("Unknown Blood Test XYZ")
        assert result is None

    def test_no_match_empty_string(self, matching_service):
        """Test that empty string returns None."""
        result = matching_service.find_canonical_match("")
        assert result is None

        result = matching_service.find_canonical_match("   ")
        assert result is None

    def test_no_match_none(self, matching_service):
        """Test that None input returns None."""
        result = matching_service.find_canonical_match(None)
        assert result is None

    # Test get_test_info
    def test_get_test_info_valid(self, matching_service):
        """Test getting test info for valid canonical name."""
        info = matching_service.get_test_info("Hemoglobin")

        assert info is not None
        assert info["test_name"] == "Hemoglobin"
        assert info["abbreviation"] == "HGB"
        assert info["test_code"] == "718-7"
        assert "HGB" in info["common_names"]
        assert "Hb" in info["common_names"]

    def test_get_test_info_case_insensitive(self, matching_service):
        """Test that get_test_info is case-insensitive."""
        info = matching_service.get_test_info("HEMOGLOBIN")

        assert info is not None
        assert info["test_name"] == "Hemoglobin"

    def test_get_test_info_invalid(self, matching_service):
        """Test getting test info for invalid name."""
        info = matching_service.get_test_info("Unknown Test")
        assert info is None

    # Test get_all_canonical_names
    def test_get_all_canonical_names(self, matching_service):
        """Test getting list of all canonical test names."""
        all_names = matching_service.get_all_canonical_names()

        assert isinstance(all_names, list)
        assert len(all_names) > 0
        assert "White Blood Cell Count" in all_names
        assert "Hemoglobin" in all_names
        assert "Total Cholesterol" in all_names
        assert "Thyroid Stimulating Hormone" in all_names

    # Test edge cases
    def test_match_priority_canonical_over_abbreviation(self, matching_service):
        """Test that canonical name has priority over abbreviation."""
        # If a test has both a canonical name and abbreviation that match,
        # canonical should take priority
        result = matching_service.find_canonical_match("Hemoglobin")
        assert result == "Hemoglobin"

    def test_match_complex_names(self, matching_service):
        """Test matching complex test names."""
        result = matching_service.find_canonical_match(
            "Mean Corpuscular Hemoglobin Concentration"
        )
        assert result == "Mean Corpuscular Hemoglobin Concentration"

        result = matching_service.find_canonical_match("MCHC")
        assert result == "Mean Corpuscular Hemoglobin Concentration"

    def test_ratio_tests(self, matching_service):
        """Test matching ratio-based tests."""
        result = matching_service.find_canonical_match("BUN/Creatinine Ratio")
        assert result == "BUN/Creatinine Ratio"

        result = matching_service.find_canonical_match("BUN/Cr")
        assert result == "BUN/Creatinine Ratio"

    @pytest.mark.parametrize(
        "name", ["LDL/HDL Ratio", "LDL/HDL", "LDL/HDL Index", "LDL/HDL Quotient"]
    )
    def test_ldl_hdl_ratio_aliases(self, matching_service, name):
        assert matching_service.find_canonical_match(name) == "LDL/HDL Ratio"

    @pytest.mark.parametrize(
        "name",
        [
            "Total Cholesterol/HDL Ratio",
            "Cholesterol/HDL Ratio",
            "CHOL/HDLC RATIO",
            "Cholesterol Ratio",
            "Chol/HDL Ratio",
            "T. Chol/HDL Ratio",
            "TC/HDL Ratio",
            "TC/HDL",
            "CHOL/HDL",
        ],
    )
    def test_total_cholesterol_hdl_ratio_aliases(self, matching_service, name):
        """Regression for #1221: total cholesterol/HDL is a different test from LDL/HDL."""
        assert (
            matching_service.find_canonical_match(name) == "Total Cholesterol/HDL Ratio"
        )

    # Test specific important tests
    def test_glucose_matching(self, matching_service):
        """Test glucose test matching."""
        glucose_variations = [
            "Glucose",
            "Blood Glucose",
            "Blood Sugar",
            "Glu",
        ]

        for variation in glucose_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "Glucose", f"Failed to match: {variation}"

    def test_hba1c_matching(self, matching_service):
        """Test HbA1c matching."""
        hba1c_variations = [
            "Hemoglobin A1c",
            "HbA1c",
            "A1c",
            "Glycated Hemoglobin",
        ]

        for variation in hba1c_variations:
            result = matching_service.find_canonical_match(variation)
            assert result == "Hemoglobin A1c", f"Failed to match: {variation}"

    def test_thyroid_matching(self, matching_service):
        """Test thyroid test matching."""
        result = matching_service.find_canonical_match("TSH")
        assert result == "Thyroid Stimulating Hormone"

        result = matching_service.find_canonical_match("Thyrotropin")
        assert result == "Thyroid Stimulating Hormone"

        result = matching_service.find_canonical_match("Free T4")
        assert result == "Free T4"

        result = matching_service.find_canonical_match("FT4")
        assert result == "Free T4"

    def test_electrolyte_matching(self, matching_service):
        """Test electrolyte matching."""
        result = matching_service.find_canonical_match("Sodium")
        assert result == "Sodium"

        result = matching_service.find_canonical_match("Na")
        assert result == "Sodium"

        result = matching_service.find_canonical_match("Potassium")
        assert result == "Potassium"

        result = matching_service.find_canonical_match("K")
        assert result == "Potassium"


class TestLookupCollisionWarning:
    """The matcher must log a warning when data drift causes a silent remap."""

    def test_duplicate_abbreviation_logs_warning(self, caplog):
        from app.services.canonical_test_matching import CanonicalTestMatchingService

        fake_library = [
            {"test_name": "Test A", "abbreviation": "X", "common_names": []},
            {"test_name": "Test B", "abbreviation": "X", "common_names": []},
        ]

        with patch(
            "app.services.canonical_test_matching.get_tests", return_value=fake_library
        ), patch(
            "app.services.canonical_test_matching.get_all_canonical_names",
            return_value=["Test A", "Test B"],
        ), caplog.at_level(
            logging.WARNING, logger="app.services.canonical_test_matching"
        ):
            CanonicalTestMatchingService()

        assert any(
            "Test library collision detected at startup" in record.message
            and getattr(record, "collision_type", None) == "abbreviation"
            for record in caplog.records
        )

    def test_clean_library_logs_no_collision_warnings(self, caplog):
        from app.services.canonical_test_matching import CanonicalTestMatchingService

        fake_library = [
            {"test_name": "Test A", "abbreviation": "A", "common_names": ["alpha"]},
            {"test_name": "Test B", "abbreviation": "B", "common_names": ["beta"]},
        ]

        with patch(
            "app.services.canonical_test_matching.get_tests", return_value=fake_library
        ), patch(
            "app.services.canonical_test_matching.get_all_canonical_names",
            return_value=["Test A", "Test B"],
        ), caplog.at_level(
            logging.WARNING, logger="app.services.canonical_test_matching"
        ):
            CanonicalTestMatchingService()

        assert not any(
            "Test library collision detected at startup" in record.message
            for record in caplog.records
        )


class TestHepatitisAndAutoimmuneGastritisAliases:
    """Lock in which lab order names link to the HBsAg, APCA and IFAB entries."""

    @pytest.mark.parametrize(
        "lab_name, canonical",
        [
            ("HBsAg", "Hepatitis B Surface Antigen"),
            ("HBs-Antigen", "Hepatitis B Surface Antigen"),
            ("HBsAg Screen", "Hepatitis B Surface Antigen"),
            ("Hepatitis B Surface Ag Screen", "Hepatitis B Surface Antigen"),
            (
                "Hepatitis B Surface Antigen w/Reflex Confirmation",
                "Hepatitis B Surface Antigen",
            ),
            ("Parietal Cell Antibody, ELISA", "Parietal Cell Antibody"),
            ("Parietal Cell Antibodies, IgG", "Parietal Cell Antibody"),
            ("Antiparietal Cell Antibody", "Parietal Cell Antibody"),
            ("Intrinsic Factor Ab", "Intrinsic Factor Antibody"),
            ("Anti-Intrinsic Factor Antibody", "Intrinsic Factor Antibody"),
        ],
    )
    def test_lab_names_resolve_to_their_entry(self, lab_name, canonical):
        assert canonical_test_matching.find_canonical_match(lab_name) == canonical

    def test_surface_antibody_stays_separate_from_antigen(self):
        """Anti-HBs shows immunity and HBsAg shows infection: never the same trend."""
        assert (
            canonical_test_matching.find_canonical_match("Anti-HBs")
            == "Hepatitis B Surface Antibody"
        )

    @pytest.mark.parametrize(
        "lab_name",
        [
            # A separate qualitative test (LOINC 31444-3), not this U/mL entry.
            "Intrinsic Factor Blocking Antibody",
            "Intrinsic Factor Blocking Ab",
            # Screen-plus-titer orders would put "1:40" on the U/mL trend.
            "Parietal Cell Ab W/Refl Titer",
            "Parietal Cell Antibody with Reflex to Titer",
        ],
    )
    def test_different_assays_do_not_resolve(self, lab_name):
        assert canonical_test_matching.find_canonical_match(lab_name) is None


class TestBiopsyEntries:
    """Lock in the biopsy library entries: qualitative pathology results."""

    @pytest.mark.parametrize(
        "lab_name, canonical",
        [
            ("Biopsy", "Biopsy"),
            ("Tissue Biopsy", "Biopsy"),
            ("Skin Biopsy", "Skin Biopsy"),
            ("Skin Punch Biopsy", "Skin Biopsy"),
            ("Dermatopathology", "Skin Biopsy"),
            ("Bone Marrow Biopsy", "Bone Marrow Biopsy"),
            ("BMB", "Bone Marrow Biopsy"),
            ("Bone Marrow Trephine Biopsy", "Bone Marrow Biopsy"),
        ],
    )
    def test_lab_names_resolve_to_their_entry(self, lab_name, canonical):
        assert canonical_test_matching.find_canonical_match(lab_name) == canonical

    @pytest.mark.parametrize("name", ["Biopsy", "Skin Biopsy", "Bone Marrow Biopsy"])
    def test_entries_are_qualitative_pathology_results(self, name):
        """A biopsy is a finding, not a number: it must not default to quantitative."""
        info = canonical_test_matching.get_test_info(name)
        assert info is not None
        assert info["category"] == "pathology"
        assert info["result_type"] == "qualitative"
        assert info["default_unit"] == ""

    def test_histopathology_is_not_treated_as_a_biopsy(self):
        """Histopathology also covers resections; the form maps it to the report panel."""
        assert canonical_test_matching.find_canonical_match("Histopathology") is None

    def test_specific_biopsy_names_do_not_collapse_into_generic_entry(self):
        """Organ-specific entries keep their own trend instead of the generic one."""
        assert canonical_test_matching.find_canonical_match("Skin Biopsy") != "Biopsy"
        assert (
            canonical_test_matching.find_canonical_match("Bone Marrow Biopsy")
            != "Biopsy"
        )


class TestCytologyMolecularAndFlowEntries:
    """Lock in the cytology, IHC, molecular, flow cytometry and cytogenetics entries."""

    EXPECTED_RESULT_TYPES = {
        "Cytology": "qualitative",
        "Immunohistochemistry": "qualitative",
        "Molecular Pathology": "qualitative",
        "Flow Cytometry": "textual",
        "Cytogenetics": "textual",
    }

    @pytest.mark.parametrize(
        "lab_name, canonical",
        [
            ("Cytology", "Cytology"),
            ("Pap Smear", "Cytology"),
            ("Papanicolaou Test", "Cytology"),
            ("Fine Needle Aspiration", "Cytology"),
            ("FNA", "Cytology"),
            ("IHC", "Immunohistochemistry"),
            ("Immunohistochemical Staining", "Immunohistochemistry"),
            ("In Situ Hybridization", "Molecular Pathology"),
            ("FISH", "Molecular Pathology"),
            ("Immunophenotyping", "Flow Cytometry"),
            ("Flow Cytometry Report", "Flow Cytometry"),
            ("Karyotype", "Cytogenetics"),
            ("Chromosome Analysis", "Cytogenetics"),
        ],
    )
    def test_lab_names_resolve_to_their_entry(self, lab_name, canonical):
        assert canonical_test_matching.find_canonical_match(lab_name) == canonical

    @pytest.mark.parametrize("name", list(EXPECTED_RESULT_TYPES))
    def test_entries_are_pathology_with_the_expected_result_type(self, name):
        """Pap, IHC and molecular results are pos/neg; flow and cytogenetics are reports."""
        info = canonical_test_matching.get_test_info(name)
        assert info is not None
        assert info["category"] == "pathology"
        assert info["result_type"] == self.EXPECTED_RESULT_TYPES[name]
        assert info["default_unit"] == ""

    def test_pcr_stays_with_infectious_disease_tests(self):
        """PCR is used far beyond pathology, so it is not an alias of the molecular entry."""
        assert canonical_test_matching.find_canonical_match("PCR") is None


class TestOgttInsulinProthrombinActivityUrineClarityHsCrpAnionGapAndHPylori:
    """Lock in the 2-hour insulin, PT%, urine clarity, hsCRP, anion gap and H. pylori entries."""

    @pytest.mark.parametrize(
        "lab_name, canonical",
        [
            ("INS-2H-GLU", "Insulin, 2-Hour Post-Glucose"),
            ("Insulin 2 Hours", "Insulin, 2-Hour Post-Glucose"),
            ("Insulin 2h", "Insulin, 2-Hour Post-Glucose"),
            ("2-Hour OGTT Insulin", "Insulin, 2-Hour Post-Glucose"),
            ("Insulin, 2 Hours Post 75g Glucose", "Insulin, 2-Hour Post-Glucose"),
            ("Insulin (2h) Post-OGTT", "Insulin, 2-Hour Post-Glucose"),
            ("INS-2H-PP", "Insulin, 2-Hour Postprandial"),
            ("2-Hour Postprandial Insulin", "Insulin, 2-Hour Postprandial"),
            ("Insulin, 2 Hours Post Meal", "Insulin, 2-Hour Postprandial"),
            ("Postprandial Insulin 2h", "Insulin, 2-Hour Postprandial"),
            ("PT%", "Prothrombin Activity"),
            ("PT %", "Prothrombin Activity"),
            ("Prothrombin Time %", "Prothrombin Activity"),
            ("Quick %", "Prothrombin Activity"),
            ("Quick-Wert", "Prothrombin Activity"),
            ("Temps de Quick (%)", "Prothrombin Activity"),
            ("Taux de Prothrombine", "Prothrombin Activity"),
            ("TP %", "Prothrombin Activity"),
            ("Clarity Ur", "Urine Clarity"),
            ("Clarity of Urine", "Urine Clarity"),
            ("Urine Appearance", "Urine Clarity"),
            ("Urine Turbidity", "Urine Clarity"),
            ("hsCRP", "High-Sensitivity C-Reactive Protein"),
            ("hs-CRP", "High-Sensitivity C-Reactive Protein"),
            ("High Sensitivity CRP", "High-Sensitivity C-Reactive Protein"),
            ("C-Reactive Protein, High Sensitivity", "High-Sensitivity C-Reactive Protein"),
            ("CRP-HS", "High-Sensitivity C-Reactive Protein"),
            ("Cardiac CRP", "High-Sensitivity C-Reactive Protein"),
            ("us-CRP", "High-Sensitivity C-Reactive Protein"),
            ("Anion Gap", "Anion Gap"),
            ("AG", "Anion Gap"),
            ("AnGAP", "Anion Gap"),
            ("Serum Anion Gap", "Anion Gap"),
            ("H. pylori Antibody", "Helicobacter pylori IgG"),
            ("Helicobacter pylori Antibody", "Helicobacter pylori IgG"),
            ("H. pylori IgG", "Helicobacter pylori IgG"),
            ("Helicobacter pylori IgG", "Helicobacter pylori IgG"),
            ("Helicobacter pylori IgG Antibody", "Helicobacter pylori IgG"),
        ],
    )
    def test_lab_names_resolve_to_their_entry(self, lab_name, canonical):
        assert canonical_test_matching.find_canonical_match(lab_name) == canonical

    def test_fasting_insulin_stays_separate_from_timed_insulin(self):
        """A fasting or random insulin must not land on a 2-hour challenge trend."""
        assert canonical_test_matching.find_canonical_match("Insulin") == "Insulin"
        assert (
            canonical_test_matching.find_canonical_match("Fasting Insulin") == "Insulin"
        )
        assert canonical_test_matching.find_canonical_match("Serum Insulin") == "Insulin"

    def test_ogtt_insulin_stays_separate_from_postprandial_insulin(self):
        """75 g glucose challenge and a meal challenge are different tests."""
        assert (
            canonical_test_matching.find_canonical_match("2-Hour OGTT Insulin")
            == "Insulin, 2-Hour Post-Glucose"
        )
        assert (
            canonical_test_matching.find_canonical_match("2-Hour Postprandial Insulin")
            == "Insulin, 2-Hour Postprandial"
        )

    def test_prothrombin_time_and_total_protein_stay_separate(self):
        """PT is seconds and TP is total protein; PT% is the activity result."""
        assert canonical_test_matching.find_canonical_match("PT") == "Prothrombin Time"
        assert (
            canonical_test_matching.find_canonical_match("Prothrombin Time")
            == "Prothrombin Time"
        )
        assert canonical_test_matching.find_canonical_match("TP") == "Total Protein"
        assert canonical_test_matching.find_canonical_match("INR") == "INR"
        assert canonical_test_matching.find_canonical_match("PTT") == (
            "Partial Thromboplastin Time"
        )

    def test_loinc_codes_match_the_assays(self):
        """5894-1 is PT actual/normal (%). PTT had been given that code by mistake."""
        assert (
            canonical_test_matching.get_test_info("Prothrombin Activity")["test_code"]
            == "5894-1"
        )
        assert (
            canonical_test_matching.get_test_info("Partial Thromboplastin Time")[
                "test_code"
            ]
            == "14979-9"
        )
        assert (
            canonical_test_matching.get_test_info("Prothrombin Time")["test_code"]
            == "5902-2"
        )
        assert (
            canonical_test_matching.get_test_info("Anion Gap")["test_code"] == "10466-1"
        )
        assert (
            canonical_test_matching.get_test_info("C-Reactive Protein")["test_code"]
            == "1988-5"
        )
        assert (
            canonical_test_matching.get_test_info(
                "High-Sensitivity C-Reactive Protein"
            )["test_code"]
            == "30522-7"
        )
        assert (
            canonical_test_matching.get_test_info("Helicobacter pylori IgG")["test_code"]
            == "5176-3"
        )

    def test_urine_color_stays_separate_from_clarity(self):
        assert canonical_test_matching.find_canonical_match("Urine Color") == "Urine Color"
        assert (
            canonical_test_matching.find_canonical_match("Urine Clarity")
            == "Urine Clarity"
        )

    def test_standard_crp_stays_separate_from_high_sensitivity_crp(self):
        """Standard CRP measures inflammation; hsCRP is the cardiac-risk assay."""
        assert canonical_test_matching.find_canonical_match("CRP") == "C-Reactive Protein"
        assert (
            canonical_test_matching.find_canonical_match("C-Reactive Protein")
            == "C-Reactive Protein"
        )
        assert (
            canonical_test_matching.find_canonical_match("hsCRP")
            == "High-Sensitivity C-Reactive Protein"
        )

    def test_albumin_globulin_ratio_stays_separate_from_anion_gap(self):
        """A/G is a protein ratio; AG is the calculated anion gap."""
        assert (
            canonical_test_matching.find_canonical_match("A/G")
            == "Albumin/Globulin Ratio"
        )
        assert canonical_test_matching.find_canonical_match("AG") == "Anion Gap"

    @pytest.mark.parametrize(
        "lab_name",
        [
            # Bare descriptors would steal unrelated names.
            "Appearance",
            "Aspect",
            "Transparency",
            "Turbidity",
            # Factor II activity is a different assay from routine PT%.
            "Factor II Activity",
            "Factor II",
            # Generic Quick/order names are too broad for this percent entry.
            "Quick Test",
            # Temps de Quick is prothrombin time in seconds, not the percent result.
            "Temps de Quick",
            # Prothrombin ratio is patient time over normal time, not activity %.
            "Prothrombin Ratio %",
            # Coagulation activity % fits any clotting-factor activity test.
            "Coagulation Activity %",
            # Untimed insulin labels mix 30/60/120-minute readings into the 2-hour trend.
            "Insulin Post Glucose Load",
            "Insulin After Glucose Load",
            "Postprandial Insulin",
            "Post-Meal Insulin",
            "PP Insulin",
            "Serum Insulin Postprandial",
            # Bare H. pylori lines are often breath or stool tests, not serum IgG.
            "H. pylori",
            "H pylori",
            "Helicobacter pylori",
            # Stool antigen is a different assay from serum IgG (LOINC 17780-8).
            "H. pylori Antigen",
            "Helicobacter pylori Stool Antigen",
            "H. pylori Stool Antigen",
        ],
    )
    def test_ambiguous_names_do_not_resolve(self, lab_name):
        assert canonical_test_matching.find_canonical_match(lab_name) is None

    @pytest.mark.parametrize(
        "name, unit, result_type, category",
        [
            ("Insulin, 2-Hour Post-Glucose", "uU/mL", "quantitative", "endocrinology"),
            ("Insulin, 2-Hour Postprandial", "uU/mL", "quantitative", "endocrinology"),
            ("Prothrombin Activity", "%", "quantitative", "hematology"),
            ("Urine Clarity", "", "textual", "chemistry"),
            (
                "High-Sensitivity C-Reactive Protein",
                "mg/L",
                "quantitative",
                "cardiology",
            ),
            ("Anion Gap", "mmol/L", "quantitative", "chemistry"),
            ("Helicobacter pylori IgG", "", "quantitative", "immunology"),
        ],
    )
    def test_entries_keep_the_expected_unit_and_result_type(
        self, name, unit, result_type, category
    ):
        info = canonical_test_matching.get_test_info(name)
        assert info is not None
        assert info["default_unit"] == unit
        assert info["result_type"] == result_type
        assert info["category"] == category
