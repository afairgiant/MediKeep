"""The status of a lab test component, worked out from its result and reference range.

The web form works the status out itself (calculateStatus in
frontend/src/utils/labTestComponentUtils.ts) and shows it read-only. This is the same
calculation for the backend, so a component saved by another client gets the status the
form would have shown. Keep the two in step.
"""

import re
from dataclasses import dataclass
from typing import Optional

_NUMBER = r"(-?\d+(?:\.\d+)?)"
_RANGE = re.compile(rf"^{_NUMBER}\s*-\s*{_NUMBER}")
_UPPER = re.compile(rf"^(<=?|≤)\s*{_NUMBER}")
_LOWER = re.compile(rf"^(>=?|≥)\s*{_NUMBER}")

_QUALITATIVE_STATUS = {
    "positive": "abnormal",
    "detected": "abnormal",
    "negative": "normal",
    "undetected": "normal",
}


@dataclass(frozen=True)
class RefRange:
    """Numeric bounds read from a free-text reference range."""

    min: Optional[float] = None
    max: Optional[float] = None
    # "> N" and "< N" leave N itself out of the range
    min_exclusive: bool = False
    max_exclusive: bool = False


def parse_ref_range_text(text: Optional[str]) -> RefRange:
    """Bounds from "X - Y", "< N", "<= N", "> N" or ">= N" (a trailing unit is
    ignored); anything else has none."""
    if not text:
        return RefRange()
    trimmed = text.strip()
    if match := _RANGE.match(trimmed):
        return RefRange(min=float(match[1]), max=float(match[2]))
    if match := _UPPER.match(trimmed):
        return RefRange(max=float(match[2]), max_exclusive=match[1] == "<")
    if match := _LOWER.match(trimmed):
        return RefRange(min=float(match[2]), min_exclusive=match[1] == ">")
    return RefRange()


def calculate_component_status(  # pylint: disable=too-many-arguments
    *,
    result_type: Optional[str],
    value: Optional[float],
    ref_range_min: Optional[float],
    ref_range_max: Optional[float],
    ref_range_text: Optional[str] = None,
    qualitative_value: Optional[str] = None,
    use_range_text: bool = False,
) -> Optional[str]:
    """normal, high or low for a number against its range, normal or abnormal for a
    qualitative result, and None where there is nothing to compare.

    The numeric bounds are inclusive and win over the text. The text is read only when
    use_range_text is set, as the web form does; the schemas leave it off so a save
    through the API is unchanged.
    """
    kind = result_type or "quantitative"
    if kind == "qualitative":
        return _QUALITATIVE_STATUS.get(qualitative_value or "")
    if kind != "quantitative" or value is None:
        return None
    bounds = RefRange(min=ref_range_min, max=ref_range_max)
    if use_range_text and bounds.min is None and bounds.max is None:
        bounds = parse_ref_range_text(ref_range_text)
    return _against(value, bounds)


def _against(value: float, bounds: RefRange) -> Optional[str]:
    """low, normal or high for value against the bounds; None if there are none."""
    if bounds.min is None and bounds.max is None:
        return None
    if bounds.min is not None and (
        value <= bounds.min if bounds.min_exclusive else value < bounds.min
    ):
        return "low"
    if bounds.max is not None and (
        value >= bounds.max if bounds.max_exclusive else value > bounds.max
    ):
        return "high"
    return "normal"
