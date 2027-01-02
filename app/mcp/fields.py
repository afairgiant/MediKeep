"""The description of one value an agent sets, shared by the record and link tools."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Field:  # pylint: disable=too-many-instance-attributes
    """A value an agent sets.

    kind is integer, number, text, choice, boolean, tags, list (of short text), date (a
    calendar day), time
    (a wall-clock time without a zone), datetime (an instant, with a zone) or object
    (a group of keys stored together) or objects (a list of such groups, replaced whole;
    maximum is how many). A key of a group may also be a phone or a url;
    no schema checks a key, so app.mcp.writes applies all of its rules.
    """

    name: str
    kind: str
    description: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    max_length: Optional[int] = None
    choices: tuple[str, ...] = ()
    # The column cannot be null and the field is not required: left out of a new
    # record it gets its default, and an update cannot clear it
    non_nullable: bool = False
    # The column cannot be null, but the schema stores no text as the empty string, as
    # the web form does: left out or cleared, the field is saved as ""
    stored_empty: bool = False
    # The keys of a group (kind object): an update changes only the keys sent. Also the
    # keys of each entry of a list (kind objects)
    fields: tuple["Field", ...] = ()
    # Set when the record is created; an update cannot change it
    create_only: bool = False
