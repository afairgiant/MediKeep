"""
LabCorp-specific PDF parser - Version 2
Better handling of LabCorp's actual table format from pdfplumber extraction.
"""

import re
from typing import List, Optional

from app.core.logging.config import get_logger

from .base_parser import BaseLabParser, LabTestResult

logger = get_logger(__name__, "app")


class LabCorpParserV2(BaseLabParser):
    """Improved parser for LabCorp lab results."""

    LAB_NAME = "LabCorp"

    # One result row. The current result is always the first number after the
    # name (and optional footnote marker); the previous result, its date, the
    # unit and the reference interval follow in the "rest" group.

    # Name: an optional initial ("T. Chol/HDL Ratio"), then letters, digits and
    # the punctuation seen in test names. OCR artifacts are allowed here and
    # removed by clean_test_name() after matching.
    _NAME = r'(?P<name>(?:[A-Z]\.\s+)?[%A-Za-z"\'^<>][A-Za-z0-9\s,()/\-%"\'^<>]+?)'

    # Footnote marker: a zero-padded two-digit index into the report's
    # "Performing Labs" legend ("01: BN - Labcorp Burlington"), sometimes printed
    # directly against the name ("Creatinine01"). The zero padding is what tells
    # it apart from a real two-digit result such as an eGFR of 75, which has no
    # marker. It is never read out of a number ("2024", "1.05").
    _MARKER = r"\s*(?<![\d.])(?P<marker>0[1-9])"

    # Current result, then flag and the rest. "<3.0" is a below-range result. A
    # zero-padded integer ("01") is a marker, never a result: without this, a row
    # with text after its marker ("Hep C Virus Ab 01 Non Reactive") would give up
    # the marker and store 1.0 as the result.
    _CURRENT_AND_REST = (
        r"\s+(?P<current>[<>]?(?!0\d)\d+\.?\d*)"
        r"(?:\s+(?P<flag>High|Low|Critical|H|L))?"
        r"(?=\s|$)(?P<rest>.*)$"
    )

    # Tried first. The marker is what separates a name that holds a number
    # ("CA 125 01 18.0 ...") from the result that follows it.
    _MARKED_ROW_PATTERN = re.compile("^" + _NAME + _MARKER + _CURRENT_AND_REST)

    # Calculated results, such as eGFR, have no marker ("eGFR 88 84 ...")
    _UNMARKED_ROW_PATTERN = re.compile("^" + _NAME + _CURRENT_AND_REST)

    # Reference interval at the end of the unit/interval text
    _REFERENCE = r"(?:\d+\.?\d*\s*-\s*\d+\.?\d*|[<>≤≥]=?\s*\d+\.?\d*|Not\s+Estab\.?)"
    _UNIT_AND_REFERENCE = re.compile(
        rf"^(?P<unit>.*?)\s*(?P<reference>{_REFERENCE})\s*$", re.IGNORECASE
    )

    # The previous result is followed by its date; the unit comes after that
    _PREVIOUS_RESULT_DATE = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")
    _LEADING_NUMBER = re.compile(r"^[<>]?\d+\.?\d*\*?\s+")

    # "Albumin/Creatinine Ratio,Urine (Cont.)": a section heading repeated on the
    # next page, directly above its first row
    _CONTINUED_HEADING = re.compile(r"\(cont(?:\.|inued|'d)?\)\s*$", re.IGNORECASE)

    # Text that is only a reference interval; "10 - 24" starts with a number
    # that must not be taken for a previous result
    _REFERENCE_ONLY = re.compile(rf"^{_REFERENCE}$", re.IGNORECASE)

    # A date, or a date garbled by OCR ("11/23/2O22"), is never a unit
    _DATE_FRAGMENT = re.compile(r"\d{1,2}/\d{1,2}/\w{2,4}")

    # "mg/g creat" -> "mg/g": the preview reads a unit as a single token
    _UNIT_DESCRIPTOR = re.compile(r"(?<=mg/g)\s+creat\b", re.IGNORECASE)

    def can_parse(self, text: str) -> bool:
        """Detect LabCorp format by looking for signature elements."""
        indicators = [
            r"Laboratory Corporation of America",
            r"©\d{4} Laboratory Corporation",
            r"labcorp",
            r"Date Created and Stored.*Final Report",
        ]

        return any(re.search(pattern, text, re.IGNORECASE) for pattern in indicators)

    def parse(self, text: str) -> List[LabTestResult]:
        """
        Parse LabCorp results using pattern matching.

        LabCorp lines look like:
        TestName 01 5.4 5.6 05/13/2022 x10E3/uL 3.4-10.8

        Pattern: TestName [01/02/etc] CurrentValue [Flag] PreviousValue Date Unit RefRange
        """
        results = []
        lines = text.split("\n")

        # Extract date from PDF header (applies to all tests)
        test_date = self.extract_date_from_text(text)
        if test_date:
            logger.info(f"📅 Extracted test date: {test_date}")
        else:
            logger.warning("⚠️  No test date found in PDF")

        logger.info("=" * 80)
        logger.info("LABCORP PARSER V2 - PROCESSING LINES")
        logger.info("=" * 80)

        # Use index-based loop to support multi-line parsing
        i = 0
        while i < len(lines):
            line = lines[i].strip()

            # Skip empty lines
            if not line:
                i += 1
                continue

            # Try single-line parse first
            result = self._parse_line(line, test_date=test_date)
            if result:
                logger.info(
                    f"✓ PARSED (single): {result.test_name} = {result.value} {result.unit}"
                )
                results.append(result)
                i += 1
                continue

            # Try multi-line parse (combine with next line), unless this line is
            # the heading of a section continued from the page before: that is
            # not the first half of the next row's wrapped test name
            if i + 1 < len(lines) and not self._CONTINUED_HEADING.search(line):
                next_line = lines[i + 1].strip()
                combined = line + " " + next_line
                result = self._parse_line(combined, test_date=test_date)
                if result:
                    logger.info(
                        f"✓ PARSED (multi-line): {result.test_name} = {result.value} {result.unit}"
                    )
                    logger.info(f"  Line 1: {line[:60]}")
                    logger.info(f"  Line 2: {next_line[:60]}")
                    results.append(result)
                    i += 2  # Skip both lines
                    continue

            # No match, skip line
            logger.info(f"✗ SKIPPED: {line[:80]}")
            i += 1

        logger.info("=" * 80)
        logger.info(f"TOTAL PARSED: {len(results)} components")
        logger.info("=" * 80)

        return results

    def _parse_line(self, line: str, test_date: str = None) -> Optional[LabTestResult]:
        """
        Parse a single line looking for lab result pattern.

        Pattern: TestName [marker] Current [Flag] [Previous [Date]] [Unit] [Range]
        """
        # Skip obvious noise first
        if self._is_noise(line):
            return None

        # Clean OCR artifacts before parsing
        line = self.clean_ocr_artifacts(line)

        match = self._MARKED_ROW_PATTERN.match(line)
        if not match:
            match = self._UNMARKED_ROW_PATTERN.match(line)
        if not match:
            return None

        # Reject if the name is likely not a real test
        test_name = self.clean_test_name(match.group("name"))
        if not self._is_valid_test_name(test_name):
            return None

        rest = match.group("rest")
        unit, ref_range = self._split_unit_and_reference(rest)

        # A real row carries a previous result, a unit or a reference interval;
        # without any of them the numbers are most likely something else.
        if not (unit or ref_range or self._PREVIOUS_RESULT_DATE.search(rest)):
            return None

        current = match.group("current")
        if current[0] in "<>":
            # Below/above the measuring range: the exact value isn't known
            value, qualitative_value = None, current
        else:
            value, qualitative_value = float(current), ""

        return LabTestResult(
            test_name=test_name,
            value=value,
            unit=unit,
            reference_range=ref_range,
            flag=match.group("flag") or "",
            # Slightly lower confidence without a footnote marker
            confidence=0.95 if match.groupdict().get("marker") else 0.9,
            test_date=test_date,
            qualitative_value=qualitative_value,
        )

    def _split_unit_and_reference(self, rest: str) -> tuple:
        """
        Split the text after the current result into (unit, reference interval).

        LabCorp format: "[Previous] [Date] Unit RefRange", for example
        "391 373 05/13/2022 ng/dL 264-916". A first-time result has no previous
        result or date: "ug/mL Not Estab.".
        """
        rest = rest.strip()

        date_match = self._PREVIOUS_RESULT_DATE.search(rest)
        if date_match:
            rest = rest[date_match.end() :].strip()
        else:
            # No date (for example garbled by OCR): drop a leading previous
            # result, unless all that is left is a reference interval
            if not self._REFERENCE_ONLY.match(rest):
                rest = self._LEADING_NUMBER.sub("", rest, count=1)

        match = self._UNIT_AND_REFERENCE.match(rest)
        if match:
            unit_text, ref_range = match.group("unit"), match.group("reference")
        else:
            unit_text, ref_range = rest, self._extract_range(rest)

        # A unit alone is a single token. More text after it, with no reference
        # interval or previous date, is a sentence that happens to hold a number
        # ("PSA value 0.2 ng/mL or greater followed by ..."), not a result row.
        if (
            not ref_range
            and not date_match
            and len(self._UNIT_DESCRIPTOR.sub("", unit_text).split()) > 1
        ):
            return "", ""

        return self._normalize_unit(unit_text), ref_range.strip()

    def _normalize_unit(self, text: str) -> str:
        """Pick the unit, a single token, from the text before the reference."""
        text = self._UNIT_DESCRIPTOR.sub("", text)

        for token in text.split():
            # A unit has letters or a percent sign; digits alone are something else
            if re.search(r"[A-Za-zµμ%]", token) and not self._DATE_FRAGMENT.match(
                token
            ):
                return token
        return ""

    def _extract_range(self, text: str) -> str:
        """Extract reference range from text."""
        # Patterns: "3.4-10.8", ">39", "<5", "Not Estab."
        range_patterns = [
            r"(\d+\.?\d*\s*-\s*\d+\.?\d*)",  # "3.4-10.8"
            r"([><≤≥]\s*\d+\.?\d*)",  # ">39"
            r"(Not\s+Estab\.?)",  # "Not Estab."
        ]

        for pattern in range_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()

        return ""

    def _is_valid_test_name(self, name: str) -> bool:
        """
        Validate that a test name looks legitimate.
        Reject single words, common section headers, and descriptive phrases.
        """
        name_lower = name.lower().strip()

        # Reject common false positives
        invalid_names = [
            "interpretation",
            "note",
            "pdf",
            "the",
            "a",
            "an",
            "and",
            "or",
            "for",
            "with",
            "this",
            "that",
            "from",
            "by",
            "at",
            "in",
            "performing lab",
            "performing",
            "lab",
            "labs",
            "value",
            "optimal",
            "reference",
            "range",
            "test",
            "result",
            "men",
            "women",
            "avg.risk",
            "avg risk",
        ]

        if name_lower in invalid_names:
            return False

        # Reject if starts with common articles/prepositions (likely descriptive text)
        if re.match(r"^(a|an|the|for|with|this|that)\s+", name_lower):
            return False

        # Reject if it's too long (likely a sentence fragment)
        if len(name) > 60:
            return False

        # Require at least one letter (catches pure numbers)
        if not re.search(r"[A-Za-z]", name):
            return False

        return True

    def _is_noise(self, line: str) -> bool:
        """Quick check if line is obvious noise."""
        line_lower = line.lower()

        noise_keywords = [
            "patient",
            "specimen",
            "date collected",
            "ordering physician",
            "test.*current result",
            "reference interval",
            "cbc with differential",
            "metabolic panel",
            "lipid panel",
            "final report",
            "page \\d+ of",
            "labcorp",
            "enterprise report",
            "all rights reserved",
            "confidential",
            "pmid",
            "et\\.?\\s*al",
            "please note",
            "disclaimer",
            "reference range:",
            "adult males",
            "this test was",
            "fda",
            "supplemental report",
            "performing labs",
            "for inquiries",
            r"\d{2}:\s*[A-Z]{2}\s*-",  # "01: BN -"
            "date created",
            "date stored",
            "travison",
            "jcem",
            "nonobese males",
            "bmi\\s*[<>]",
            # Section headers (not test names)
            r"^interpretation\s+\d{2}",
            r"^note\s+\d{2}",
            r"^pdf\s+\d{2}",
            "performing\\s+lab",
            # Explanatory text
            "psa\\s+value.*between",
            "serum\\s+folate\\s+concentration",
            "optimal.*range",
            "a\\s+serum\\s+",
            "the\\s+reference\\s+",
        ]

        for keyword in noise_keywords:
            if re.search(keyword, line_lower):
                return True

        # Skip very short lines
        if len(line) < 5:
            return True

        # Skip lines with no numbers
        if not re.search(r"\d", line):
            return True

        return False
