"""Access levels, the catalog of what can be granted, and effective scopes."""

import pytest

from app.mcp import scopes
from app.mcp.scopes import (
    AccessLevel,
    ScopeError,
    catalog,
    dump_scopes,
    intersect,
    load_scopes,
    parse_scopes,
    widens,
)

R, W, D = AccessLevel.READ, AccessLevel.WRITE, AccessLevel.DELETE


@pytest.fixture
def everything_implemented(monkeypatch):
    """As if every category's tools existed up to delete."""
    monkeypatch.setattr(scopes, "IMPLEMENTED_LEVELS", {c: D for c in scopes.CATEGORIES})


class TestCatalog:
    def test_only_writable_categories_offer_more_than_read(self):
        offered = {entry["category"]: entry["levels"] for entry in catalog()}
        for category, levels in offered.items():
            if category in scopes.DELETABLE_CATEGORIES:
                assert levels == ["none", "read", "write", "delete"]
            elif category in scopes.WRITABLE_CATEGORIES:
                assert levels == ["none", "read", "write"]
            else:
                assert levels == ["none", "read"]
        assert list(offered) == list(scopes.CATEGORIES)

    @pytest.mark.usefixtures("everything_implemented")
    def test_read_only_categories_never_offer_more_than_read(self):
        offered = {entry["category"]: entry["levels"] for entry in catalog()}
        assert offered["documents"] == ["none", "read"]
        assert offered["vitals"] == ["none", "read", "write", "delete"]

    @pytest.mark.usefixtures("everything_implemented")
    def test_patient_details_and_directory_are_never_offered_for_delete(self):
        offered = {entry["category"]: entry["levels"] for entry in catalog()}
        assert offered["patient"] == ["none", "read", "write"]
        assert offered["directory"] == ["none", "read", "write"]


class TestParse:
    def test_delete_is_accepted_for_a_category_whose_tools_exist(self):
        assert parse_scopes({"vitals": "delete"}) == {"vitals": D}

    def test_valid_scopes_drop_none(self):
        assert parse_scopes({"patient": "read", "vitals": "none"}) == {"patient": R}

    @pytest.mark.parametrize(
        "raw",
        [
            {"patient": "delete"},  # deleting a patient deletes all its records
            {"documents": "write"},  # read only
            {"secrets": "read"},  # unknown category
            {"patient": "admin"},  # unknown level
            {"patient": 1},
            {"patient": None},
        ],
    )
    def test_anything_not_offered_is_refused(self, raw):
        with pytest.raises(ScopeError):
            parse_scopes(raw)

    @pytest.mark.usefixtures("everything_implemented")
    def test_documents_stay_read_only_and_the_directory_has_no_delete(self):
        with pytest.raises(ScopeError):
            parse_scopes({"documents": "delete"})
        assert parse_scopes({"directory": "write"}) == {"directory": W}
        with pytest.raises(ScopeError):
            parse_scopes({"directory": "delete"})

    @pytest.mark.usefixtures("everything_implemented")
    def test_patient_details_can_be_written_but_never_deleted(self):
        assert parse_scopes({"patient": "write"}) == {"patient": W}
        with pytest.raises(ScopeError):
            parse_scopes({"patient": "delete"})

    def test_level_names_are_case_insensitive(self):
        assert parse_scopes({"patient": "READ"}) == {"patient": R}


class TestLoad:
    def test_stored_values_beyond_what_is_offered_are_cut_back(self):
        """Fail closed: a stored level above what exists now grants only what exists."""
        assert load_scopes(
            {
                "patient": "delete",
                "vitals": "delete",
                "documents": "delete",
                "bogus": "read",
            }
        ) == {"patient": W, "vitals": D, "documents": R}

    @pytest.mark.parametrize("stored", [None, [], "patient:read", {"patient": "x"}])
    def test_malformed_storage_grants_nothing(self, stored):
        assert load_scopes(stored) == {}

    def test_round_trip(self):
        assert load_scopes(dump_scopes({"patient": R})) == {"patient": R}


@pytest.mark.usefixtures("everything_implemented")
class TestEffectiveScopes:
    @pytest.mark.parametrize(
        "token, matrix, expected",
        [
            ({"vitals": D}, {"vitals": R}, {"vitals": R}),
            ({"vitals": R}, {"vitals": D}, {"vitals": R}),
            ({"vitals": W}, {"vitals": W}, {"vitals": W}),
            ({"vitals": W}, {}, {}),
            ({}, {"vitals": W}, {}),
            ({"vitals": W, "patient": R}, {"patient": R}, {"patient": R}),
        ],
    )
    def test_the_lower_level_of_token_and_matrix_wins(self, token, matrix, expected):
        assert intersect(token, matrix) == expected

    def test_narrowing_the_matrix_narrows_and_widening_never_widens(self):
        token = {"vitals": W}
        assert intersect(token, {"vitals": R}) == {"vitals": R}
        assert intersect(token, {"vitals": D, "allergies": D}) == {"vitals": W}

    def test_widens(self):
        assert widens({"vitals": W}, {"vitals": R})
        assert widens({"allergies": R}, {"vitals": R})
        assert not widens({"vitals": R}, {"vitals": W})
        assert not widens({}, {"vitals": W})
