"""The backend's component status calculation, against the cases of the web form's own
calculateStatus and parseRefRangeText (frontend/src/utils/labTestComponentUtils.test.ts),
so the two stay in step."""

import pytest

from app.services.lab_component_status import (
    RefRange,
    calculate_component_status,
    parse_ref_range_text,
)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("70-100", RefRange(70, 100)),
        ("4.0 - 5.6", RefRange(4.0, 5.6)),
        ("4.0-5.6 mg/dL", RefRange(4.0, 5.6)),
        ("-5 - 5", RefRange(-5, 5)),
        ("<200", RefRange(max=200, max_exclusive=True)),
        ("<= 200", RefRange(max=200)),
        ("≤200", RefRange(max=200)),
        (">39", RefRange(min=39, min_exclusive=True)),
        (">=90", RefRange(min=90)),
        ("≥ 90", RefRange(min=90)),
        ("negative", RefRange()),
        ("", RefRange()),
        (None, RefRange()),
    ],
)
def test_range_text(text, expected):
    assert parse_ref_range_text(text) == expected


def _status(value, low=None, high=None, text=None, **extra):
    return calculate_component_status(
        result_type=extra.pop("result_type", "quantitative"),
        value=value,
        ref_range_min=low,
        ref_range_max=high,
        ref_range_text=text,
        use_range_text=extra.pop("use_range_text", True),
        **extra,
    )


@pytest.mark.parametrize(
    "args, expected",
    [
        ((None, 70, 100), None),
        ((85,), None),
        ((60, 70, 100), "low"),
        ((85, 70, 100), "normal"),
        ((120, 70, 100), "high"),
        ((70, 70, 100), "normal"),
        ((100, 70, 100), "normal"),
        ((120, None, 100), "high"),
        ((20, 39, None), "low"),
        ((60, None, None, "70-100"), "low"),
        ((85, None, None, "70-100"), "normal"),
        ((120, None, None, "70-100"), "high"),
        ((250, None, None, "<200"), "high"),
        ((200, None, None, "<200"), "high"),
        ((200, None, None, "<=200"), "normal"),
        ((90, None, None, ">90"), "low"),
        ((90, None, None, ">=90"), "normal"),
        ((90, 70, 100, "<50"), "normal"),
        ((126, None, None, "70-99"), "high"),
    ],
)
def test_quantitative_status_follows_the_form(args, expected):
    assert _status(*args) == expected


def test_the_range_text_is_read_only_when_asked():
    assert _status(126, text="70-99", use_range_text=False) is None
    assert _status(126, text="70-99") == "high"


@pytest.mark.parametrize(
    "qualitative, expected",
    [
        ("positive", "abnormal"),
        ("detected", "abnormal"),
        ("negative", "normal"),
        ("undetected", "normal"),
        (None, None),
    ],
)
def test_qualitative_status(qualitative, expected):
    assert (
        _status(None, result_type="qualitative", qualitative_value=qualitative)
        == expected
    )


def test_a_textual_result_has_no_status():
    assert _status(5, 1, 10, result_type="textual") is None
