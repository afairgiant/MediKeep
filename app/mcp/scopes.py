"""MCP access levels: the categories, what each allows, and what is implemented so far.

Scopes are stored as {category: level name}, e.g. {"patient": "read"}. A category
that is missing is "none". The levels are ordered: delete implies write implies read.
"""

from enum import IntEnum
from typing import Any, Mapping


class AccessLevel(IntEnum):
    NONE = 0
    READ = 1
    WRITE = 2
    DELETE = 3

    @property
    def label(self) -> str:
        return self.name.lower()


# Display order, which the UI follows
CATEGORIES: tuple[str, ...] = (
    "patient",
    "allergies",
    "conditions",
    "medications",
    "lab_results",
    "immunizations",
    "procedures",
    "injuries",
    "symptoms",
    "vitals",
    "visits",
    "treatments",
    "medical_equipment",
    "insurance",
    "emergency_contacts",
    "family_history",
    "imaging_studies",
    "blood_donations",
    "documents",
    "directory",
)

# Never more than read: deleting a document's metadata deletes the file.
READ_ONLY_CATEGORIES = frozenset({"documents"})

# Never more than write: deleting a patient deletes everything under it, and the
# directory is shared by every user.
NO_DELETE_CATEGORIES = frozenset({"patient", "directory"})

# Categories with tools that change records (app.mcp.writables checks it has exactly
# these)
WRITABLE_CATEGORIES = frozenset(
    {
        "patient",
        "allergies",
        "blood_donations",
        "conditions",
        "directory",
        "emergency_contacts",
        "family_history",
        "imaging_studies",
        "immunizations",
        "injuries",
        "insurance",
        "lab_results",
        "medical_equipment",
        "medications",
        "procedures",
        "symptoms",
        "treatments",
        "visits",
        "vitals",
    }
)

# Categories whose records agents can delete (app.mcp.deletes checks it has exactly
# these). Never more than the writable ones, and a category joins only when the tools
# for every kind it grants have been built.
DELETABLE_CATEGORIES = frozenset(
    {
        "allergies",
        "blood_donations",
        "conditions",
        "emergency_contacts",
        "family_history",
        "imaging_studies",
        "immunizations",
        "injuries",
        "insurance",
        "lab_results",
        "medical_equipment",
        "medications",
        "procedures",
        "symptoms",
        "treatments",
        "visits",
        "vitals",
    }
)


def _implemented(category: str) -> AccessLevel:
    if category in DELETABLE_CATEGORIES:
        return AccessLevel.DELETE
    if category in WRITABLE_CATEGORIES:
        return AccessLevel.WRITE
    return AccessLevel.READ


# The highest level each category's tools implement. Grows as tools are added;
# anything above it is refused when set and ignored when stored. Every category
# can be read.
IMPLEMENTED_LEVELS: Mapping[str, AccessLevel] = {
    category: _implemented(category) for category in CATEGORIES
}


class ScopeError(ValueError):
    """A requested scope names an unknown category or a level that is not offered."""


def max_level(category: str) -> AccessLevel:
    """The highest level that may currently be granted for category."""
    implemented = IMPLEMENTED_LEVELS.get(category, AccessLevel.NONE)
    if category in READ_ONLY_CATEGORIES:
        return min(implemented, AccessLevel.READ)
    if category in NO_DELETE_CATEGORIES:
        return min(implemented, AccessLevel.WRITE)
    return implemented


def catalog() -> list[dict[str, Any]]:
    """Every category with the levels that can be granted for it, in display order."""
    return [
        {
            "category": category,
            "levels": [
                level.label for level in AccessLevel if level <= max_level(category)
            ],
        }
        for category in CATEGORIES
    ]


def parse_scopes(raw: Mapping[str, Any]) -> dict[str, AccessLevel]:
    """Validate requested scopes; "none" entries are dropped.

    Raises:
        ScopeError: an unknown category or level, or a level that is not offered.
    """
    scopes: dict[str, AccessLevel] = {}
    for category, value in raw.items():
        if category not in CATEGORIES:
            raise ScopeError(f"Unknown category: {category}")
        level = (
            AccessLevel.__members__.get(value.upper())
            if isinstance(value, str)
            else None
        )
        if level is None:
            raise ScopeError(f"Unknown access level for {category}: {value}")
        if level > max_level(category):
            raise ScopeError(
                f"{category} can be set to at most {max_level(category).label}"
            )
        if level > AccessLevel.NONE:
            scopes[category] = level
    return scopes


def load_scopes(stored: Any) -> dict[str, AccessLevel]:
    """Read stored scopes, keeping only what is valid and offered now (fail closed)."""
    if not isinstance(stored, Mapping):
        return {}
    scopes: dict[str, AccessLevel] = {}
    for category, value in stored.items():
        level = AccessLevel.__members__.get(str(value).upper())
        if category not in CATEGORIES or level is None:
            continue
        level = min(level, max_level(category))
        if level > AccessLevel.NONE:
            scopes[category] = level
    return scopes


def dump_scopes(scopes: Mapping[str, AccessLevel]) -> dict[str, str]:
    """Scopes as stored and returned by the API, in display order."""
    return {
        category: scopes[category].label
        for category in CATEGORIES
        if scopes.get(category, AccessLevel.NONE) > AccessLevel.NONE
    }


def intersect(
    first: Mapping[str, AccessLevel], second: Mapping[str, AccessLevel]
) -> dict[str, AccessLevel]:
    """The lower level of the two for every category; categories in only one are none."""
    return {
        category: min(first[category], second[category])
        for category in first.keys() & second.keys()
        if min(first[category], second[category]) > AccessLevel.NONE
    }


def widens(new: Mapping[str, AccessLevel], old: Mapping[str, AccessLevel]) -> bool:
    """Whether new grants any category a higher level than old does."""
    return any(
        level > old.get(category, AccessLevel.NONE) for category, level in new.items()
    )


def level_of(scopes: Mapping[str, AccessLevel], category: str) -> AccessLevel:
    return scopes.get(category, AccessLevel.NONE)
