"""One rule for text typed into a record, shared by every create and update schema.

Outer spaces are not part of the text, and text of nothing but spaces is no value
(null; or the empty string where the column cannot be null, see trim_stored_text).
The rule runs before the field's own length rules, so a length is measured without
the outer spaces, as the MCP tools measure it.

    class NoteBase(BaseModel):
        title: str
        notes: Optional[str] = None

        _trim_title = trim_name("title")
        _trim_notes = trim_text("notes")
"""

from typing import Any

from pydantic import field_validator


def _no_outer_spaces(value: Any) -> Any:
    """Text without outer spaces; anything else is left for the field's type check."""
    return value.strip() if isinstance(value, str) else value


def _none_if_blank(value: Any) -> Any:
    """Text without outer spaces, or None when nothing is left."""
    text = _no_outer_spaces(value)
    return None if text == "" else text


def trim_text(*fields: str):
    """A validator that trims the optional text fields named: blank becomes null."""
    return field_validator(*fields, mode="before", check_fields=False)(_none_if_blank)


def _empty_if_none(value: Any) -> Any:
    """Text without outer spaces; nothing at all is the empty string."""
    return "" if value is None else _no_outer_spaces(value)


def trim_stored_text(*fields: str):
    """A validator that trims the optional text fields named, for a column that cannot
    be null: blank, or no value, is stored as the empty string the web form saves."""
    return field_validator(*fields, mode="before", check_fields=False)(_empty_if_none)


def trim_name(*fields: str):
    """A validator that trims the required text fields named. Blank stays blank, for
    the field's own minimum length to refuse."""
    return field_validator(*fields, mode="before", check_fields=False)(_no_outer_spaces)
