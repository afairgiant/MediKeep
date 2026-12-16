"""
Resolve immunization records to the disease components they cover.

Used by the immunization history endpoint to expand combination vaccines
(e.g., DTaP) into their components (Diphtheria, Tetanus, Pertussis) and to
present a chronological history grouped by disease.

The resolver is split into:
- ``build_library_index`` — single DB read producing a lookup structure.
- ``resolve_components`` — pure function operating on the pre-built index.

This split keeps the per-record hot path free of I/O so it can be unit-tested
in isolation and run in tight loops without surprise queries.
"""

from typing import TypedDict

from sqlalchemy.orm import Session

from app.models.clinical import Immunization, StandardizedVaccine


class LibraryIndex(TypedDict):
    by_id: dict[int, StandardizedVaccine]
    by_name: dict[str, StandardizedVaccine]
    ambiguous: dict[str, list[StandardizedVaccine]]


def _names_by_tier(vaccine: StandardizedVaccine) -> list[list[str]]:
    """Lower-cased names a library entry answers to, highest precedence first."""
    display = []
    if (
        vaccine.vaccine_name
        and vaccine.short_name
        and vaccine.short_name != vaccine.vaccine_name
    ):
        # v0.67.0's form saved the autocomplete display string as vaccine_name.
        display.append(f"{vaccine.vaccine_name} ({vaccine.short_name})")
    tiers = [
        [vaccine.vaccine_name],
        list(vaccine.common_names or []),
        [vaccine.short_name],
        display,
    ]
    return [
        list(dict.fromkeys(name.lower() for name in tier if name)) for tier in tiers
    ]


def index_names(
    vaccines: list[StandardizedVaccine],
) -> tuple[dict[str, StandardizedVaccine], dict[str, list[StandardizedVaccine]]]:
    """Map lower-cased names to library entries as ``(by_name, ambiguous)``.

    Precedence is full name, alias, short name, then the legacy display string.
    A name belongs to the highest tier it appears in; if several entries share
    it there, it goes to ``ambiguous`` and no entry is picked, so the result
    does not depend on the order of ``vaccines``.
    """
    claims_by_tier: list[dict[str, list[StandardizedVaccine]]] = []
    for vaccine in vaccines:
        for tier, names in enumerate(_names_by_tier(vaccine)):
            if tier == len(claims_by_tier):
                claims_by_tier.append({})
            for name in names:
                claims_by_tier[tier].setdefault(name, []).append(vaccine)

    by_name: dict[str, StandardizedVaccine] = {}
    ambiguous: dict[str, list[StandardizedVaccine]] = {}
    for claims in claims_by_tier:
        for name, candidates in claims.items():
            if name in by_name or name in ambiguous:
                continue
            if len(candidates) == 1:
                by_name[name] = candidates[0]
            else:
                ambiguous[name] = candidates

    return by_name, ambiguous


def build_library_index(db: Session) -> LibraryIndex:
    """Build id and lower-cased name lookups for the full vaccine library.

    Name precedence and the handling of shared names follow ``index_names``.
    """
    vaccines = db.query(StandardizedVaccine).order_by(StandardizedVaccine.id).all()
    by_name, ambiguous = index_names(vaccines)
    return {
        "by_id": {vaccine.id: vaccine for vaccine in vaccines},
        "by_name": by_name,
        "ambiguous": ambiguous,
    }


def _disease_keys_for(vaccine: StandardizedVaccine) -> list[str]:
    """Return the canonical disease keys this vaccine covers.

    ``disease_keys`` is a curated list of grouping-friendly disease names
    (e.g. ``["Polio"]``, ``["Diphtheria", "Tetanus", "Pertussis"]``). It is
    distinct from ``components``, which holds raw antigen labels for display
    ("Polio (Inactivated)", "Diphtheria toxoid") that vary between combination
    products and would fragment grouping if used as bucket keys.

    A library row whose ``disease_keys`` is missing or empty is reported as
    unmatched by the caller — the record still appears in the chronological
    By Date view, just not grouped By Disease.
    """
    return list(vaccine.disease_keys or [])


def resolve_components(
    immunization: Immunization,
    library_index: LibraryIndex,
) -> tuple[list[str], bool, StandardizedVaccine | None]:
    """Resolve an immunization to the canonical disease keys it covers.

    Returns ``(disease_keys, was_matched, matched_vaccine)``. Matching order:
      1. FK lookup via ``standardized_vaccine_id``.
      2. Exact (case-insensitive) name match through ``by_name``.
      3. A name shared by several entries → ``(keys, True, None)`` when they
         all cover the same diseases, so the record groups but is not linked.
      4. No match → ``([], False, None)``.

    ``matched_vaccine`` is returned so callers needing additional fields on
    the library entry (e.g., ``is_combined`` for response shaping) don't have
    to repeat the lookup. A library row with missing/empty ``disease_keys`` is
    reported as ``([], False, vaccine)`` — the match exists but the grouping
    data is incomplete, so the caller can distinguish "no library entry" from
    "library entry but unclassified."
    """
    vaccine: StandardizedVaccine | None = None

    if immunization.standardized_vaccine_id is not None:
        vaccine = library_index["by_id"].get(immunization.standardized_vaccine_id)

    if vaccine is None and immunization.vaccine_name:
        needle = immunization.vaccine_name.strip().lower()
        vaccine = library_index["by_name"].get(needle)
        if vaccine is None and needle in library_index["ambiguous"]:
            return _shared_disease_keys(library_index["ambiguous"][needle])

    if vaccine is None:
        return [], False, None

    disease_keys = _disease_keys_for(vaccine)
    if not disease_keys:
        return [], False, vaccine  # match exists but grouping data incomplete
    return disease_keys, True, vaccine


def _shared_disease_keys(
    candidates: list[StandardizedVaccine],
) -> tuple[list[str], bool, None]:
    """Group a name shared by several entries only when they cover the same diseases."""
    key_sets = {frozenset(_disease_keys_for(vaccine)) for vaccine in candidates}
    if len(key_sets) == 1 and next(iter(key_sets)):
        return _disease_keys_for(candidates[0]), True, None
    return [], False, None
