from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, nullslast, or_
from sqlalchemy.orm import Session, joinedload

from app.core.utils.datetime_utils import (
    facility_day_start_utc,
    facility_next_day_start_utc,
)
from app.crud.base import CRUDBase
from app.models.models import LabResult, LabTestComponent
from app.schemas.lab_test_component import (
    LabTestComponentBulkCreate,
    LabTestComponentCreate,
    LabTestComponentUpdate,
)
from app.services.canonical_test_matching import canonical_test_matching


@dataclass
class LegacyLabComponent:
    """Duck-typed stand-in for a LabTestComponent, synthesized from a
    component-less LabResult so "legacy" results can flow through the same
    response-building and trend-statistics code as real components (#1014).
    """

    id: int
    lab_result_id: int
    lab_result: Any
    test_name: str
    test_code: Optional[str]
    value: Optional[float]
    unit: Optional[str]
    ref_range_min: Optional[float]
    ref_range_max: Optional[float]
    ref_range_text: Optional[str]
    status: Optional[str]
    notes: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]
    abbreviation: Optional[str] = None
    category: Optional[str] = None
    display_order: Optional[int] = None
    canonical_test_name: Optional[str] = None
    result_type: str = "quantitative"
    qualitative_value: Optional[str] = None
    textual_value: Optional[str] = None
    is_legacy: bool = True
    # Unit of the series this result also belongs to when it has no unit of its own
    # (see _synthesize_legacy_components); None when it has one or none can be told.
    trend_unit: Optional[str] = None


def _normalized_test_name(name: Optional[str]) -> str:
    """Case-folded test name with surrounding whitespace and trailing ",;:" removed.

    The key trends group a name under; mirrors the lower(rtrim(test_name, ",;: "))
    comparison used for components in SQL.
    """
    return (name or "").strip().rstrip(",;: ").lower()


@dataclass
class _ComponentNameUsage:
    """How a patient's real components name and measure each test."""

    # normalized component test_name -> canonical name its components are grouped
    # under, or None when they group under their own name
    canonicals: Dict[str, Optional[str]]
    # normalized grouping name -> {normalized unit: unit as recorded}, blanks left out
    units: Dict[str, Dict[str, str]]


def _unit_key(unit: Optional[str]) -> str:
    """Unit as apply_unit_filter compares it: trimmed and case-folded."""
    return (unit or "").strip().lower()


def _component_name_usage(db: Session, patient_id: int) -> _ComponentNameUsage:
    """Read how a patient's components name and measure each test.

    A blank canonical_test_name (NULL, "", whitespace) means "group by test_name",
    the same rule get_by_patient_and_test_name applies to components. When the same
    name carries several canonical names, the most used one wins.
    """
    rows = (
        db.query(
            LabTestComponent.test_name,
            LabTestComponent.canonical_test_name,
            LabTestComponent.unit,
            func.count(LabTestComponent.id),
        )
        .join(LabTestComponent.lab_result)
        .filter(LabResult.patient_id == patient_id)
        .group_by(
            LabTestComponent.test_name,
            LabTestComponent.canonical_test_name,
            LabTestComponent.unit,
        )
        .all()
    )
    canonical_usage: Dict[str, Dict[str, int]] = {}
    units: Dict[str, Dict[str, str]] = {}
    for test_name, canonical, unit, count in rows:
        canonical_counts = canonical_usage.setdefault(
            _normalized_test_name(test_name), {}
        )
        canonical = (canonical or "").strip()
        if canonical:
            canonical_counts[canonical] = canonical_counts.get(canonical, 0) + count
        if _unit_key(unit):
            group_units = units.setdefault(
                _normalized_test_name(canonical or test_name), {}
            )
            group_units.setdefault(_unit_key(unit), unit.strip())

    canonicals = {
        name: (
            min(canonical_counts, key=lambda c: (-canonical_counts[c], c))
            if canonical_counts
            else None
        )
        for name, canonical_counts in canonical_usage.items()
    }
    return _ComponentNameUsage(canonicals=canonicals, units=units)


def _legacy_canonical_name(
    lab_result, component_canonicals: Dict[str, Optional[str]]
) -> Optional[str]:
    """The canonical name a component-less LabResult is grouped under, or None to
    group it under its own test_name.

    A LabResult has no canonical_test_name column, so it is derived. Components of
    the same patient with the same test_name decide it - whatever they use,
    canonical or none - so a legacy result never splits off from the series its
    same-named components belong to (a name typed without picking a library test
    has no canonical name even when the library knows it). Otherwise the library
    match applies, which is what a component entered with this name would get.
    """
    name = _normalized_test_name(lab_result.test_name)
    if name in component_canonicals:
        return component_canonicals[name]
    return canonical_test_matching.find_canonical_match(lab_result.test_name)


def _synthesize_legacy_component(
    lab_result,
    canonical_test_name: Optional[str] = None,
    trend_unit: Optional[str] = None,
) -> LegacyLabComponent:
    """Build a pseudo-component from a component-less LabResult's flat result fields.

    canonical_test_name (see _legacy_canonical_name) is what lets the result group
    and trend together with real components of the same test recorded under another
    name (e.g. a legacy "A1C" with "Hemoglobin A1c" components, #1425). The category
    comes from the library entry it names, as it does for a linked component, so a
    series whose newest reading is a legacy one is not moved to "other".

    LabResult.created_at is nullable, and it is None for rows saved before it got a
    default (#1376). That is passed through as-is rather than backfilled with the
    current time: a fabricated "now" would make an old, date-less legacy result
    sort as the most recent entry instead of the least recent (see
    _component_sort_date's date.min fallback for missing dates).

    A legacy LabResult with no numeric value but a recorded interpretation
    (labs_result: normal/abnormal/critical/...) is synthesized as "status_only" so
    it still shows up in Test Result mode instead of being silently dropped (#1025
    only handled the numeric case, which produced no rows for records that only
    ever recorded normal/abnormal, not a value).
    """
    library_entry = (
        canonical_test_matching.get_test_info(canonical_test_name)
        if canonical_test_name
        else None
    )
    return LegacyLabComponent(
        id=-lab_result.id,
        lab_result_id=lab_result.id,
        lab_result=lab_result,
        test_name=lab_result.test_name,
        test_code=lab_result.test_code,
        value=lab_result.value,
        unit=lab_result.unit,
        ref_range_min=lab_result.ref_range_min,
        ref_range_max=lab_result.ref_range_max,
        ref_range_text=lab_result.ref_range_text,
        status=lab_result.labs_result,
        notes=lab_result.notes,
        created_at=lab_result.created_at,
        updated_at=lab_result.updated_at,
        category=library_entry.get("category") if library_entry else None,
        canonical_test_name=canonical_test_name,
        trend_unit=trend_unit,
        result_type="quantitative" if lab_result.value is not None else "status_only",
    )


def _synthesize_legacy_components(
    db: Session, patient_id: int, lab_results: List[Any]
) -> List[LegacyLabComponent]:
    """_synthesize_legacy_component for each of a patient's component-less results,
    with the canonical name each one is grouped under.

    A result recorded without a unit is also given a trend_unit when every other
    reading of its test - the patient's components and the other legacy results
    grouped under the same name - uses one and the same unit: the unit is unknown,
    not different, so it belongs with that unit's series as well as the unit-less
    one (#1425). With two or more units in use it is ambiguous and gets none.
    """
    if not lab_results:
        return []
    usage = _component_name_usage(db, patient_id)
    canonicals = [_legacy_canonical_name(lr, usage.canonicals) for lr in lab_results]

    group_units = {name: dict(units) for name, units in usage.units.items()}
    for lr, canonical in zip(lab_results, canonicals):
        if _unit_key(lr.unit):
            group_name = _normalized_test_name(canonical or lr.test_name)
            group_units.setdefault(group_name, {}).setdefault(
                _unit_key(lr.unit), lr.unit.strip()
            )

    synthesized = []
    for lr, canonical in zip(lab_results, canonicals):
        trend_unit = None
        if not _unit_key(lr.unit):
            known = group_units.get(_normalized_test_name(canonical or lr.test_name))
            if known and len(known) == 1:
                trend_unit = next(iter(known.values()))
        synthesized.append(_synthesize_legacy_component(lr, canonical, trend_unit))
    return synthesized


def _recorded_date_sort_expr(completed_date_col, created_at_col):
    """coalesce(completed_date, date(created_at)) DESC, with explicit NULLS LAST.

    ORDER BY ... DESC defaults to NULLS FIRST on PostgreSQL (the production DB)
    but NULLS LAST on SQLite (the test DB) — without an explicit nullslast(), a
    row missing both dates would sort as if newest in production while the test
    suite (SQLite) shows it correctly sorting as oldest. This must match the
    Python-side tiebreak in _component_sort_date, which treats a missing date as
    the oldest possible date.
    """
    return nullslast(
        func.coalesce(completed_date_col, func.date(created_at_col)).desc()
    )


def _recorded_date(component) -> Optional[date]:
    """Mirrors the SQL coalesce(completed_date, date(created_at)); None if neither."""
    completed_date = getattr(component.lab_result, "completed_date", None)
    if completed_date:
        return completed_date
    if component.created_at:
        return component.created_at.date()
    return None


def _component_sort_date(component) -> date:
    """Mirrors the SQL coalesce(completed_date, date(created_at)) ordering."""
    return _recorded_date(component) or date.min


def _unit_matches(unit: Optional[str], wanted: Optional[str]) -> bool:
    """apply_unit_filter's rule, for a value already in memory: None = any unit,
    non-empty = case-insensitive trimmed match, empty = no unit recorded."""
    if wanted is None:
        return True
    return _unit_key(unit) == _unit_key(wanted)


def _has_legacy_result(value_col, labs_result_col):
    """True when a component-less LabResult has something to show: either a
    numeric value, or a non-blank normal/abnormal/... interpretation (#1025).

    labs_result must be checked for blank, not just NULL - at least one
    pre-existing row stores "" rather than NULL for "no interpretation
    recorded", and isnot(None) alone would treat that as eligible and
    synthesize a content-free legacy row (no value, no status to show).
    """
    return or_(
        value_col.isnot(None),
        and_(labs_result_col.isnot(None), func.trim(labs_result_col) != ""),
    )


def apply_unit_filter(query, unit_column, unit: Optional[str]):
    """Scope a query to a lab-test unit.

    None = no filter (legacy merged-across-units). Non-empty = case-insensitive,
    trimmed match. Empty string = rows with NULL or empty unit.
    """
    if unit is None:
        return query
    normalized = unit.strip().lower()
    if normalized:
        return query.filter(func.lower(func.trim(unit_column)) == normalized)
    return query.filter(or_(unit_column.is_(None), func.trim(unit_column) == ""))


class CRUDLabTestComponent(
    CRUDBase[LabTestComponent, LabTestComponentCreate, LabTestComponentUpdate]
):
    """CRUD operations for LabTestComponent"""

    def __init__(self):
        super().__init__(LabTestComponent)

    def get_by_lab_result(
        self, db: Session, *, lab_result_id: int, skip: int = 0, limit: int = 100
    ) -> List[LabTestComponent]:
        """Get all test components for a specific lab result"""
        return (
            db.query(self.model)
            .filter(self.model.lab_result_id == lab_result_id)
            .order_by(self.model.display_order.asc(), self.model.test_name.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_test_name(
        self, db: Session, *, test_name: str, skip: int = 0, limit: int = 100
    ) -> List[LabTestComponent]:
        """Get all test components by test name (case-insensitive)"""
        return (
            db.query(self.model)
            .filter(self.model.test_name.ilike(f"%{test_name}%"))
            .order_by(self.model.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_abbreviation(
        self, db: Session, *, abbreviation: str, skip: int = 0, limit: int = 100
    ) -> List[LabTestComponent]:
        """Get all test components by abbreviation (exact match, case-insensitive)"""
        return (
            db.query(self.model)
            .filter(self.model.abbreviation.ilike(abbreviation))
            .order_by(self.model.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_category(
        self, db: Session, *, category: str, skip: int = 0, limit: int = 100
    ) -> List[LabTestComponent]:
        """Get all test components by category"""
        return (
            db.query(self.model)
            .filter(self.model.category == category.lower())
            .order_by(self.model.test_name.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_status(
        self, db: Session, *, status: str, skip: int = 0, limit: int = 100
    ) -> List[LabTestComponent]:
        """Get all test components by status"""
        return (
            db.query(self.model)
            .filter(self.model.status == status.lower())
            .order_by(self.model.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_abnormal_results(
        self,
        db: Session,
        *,
        lab_result_id: Optional[int] = None,
        patient_id: Optional[int] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[LabTestComponent]:
        """Get all abnormal test results (high, low, critical, abnormal)"""
        abnormal_statuses = ["high", "low", "critical", "abnormal"]
        query = db.query(self.model).filter(self.model.status.in_(abnormal_statuses))

        if lab_result_id:
            query = query.filter(self.model.lab_result_id == lab_result_id)

        if patient_id:
            # Join with lab_results table to filter by patient_id and eager load to prevent N+1
            query = (
                query.join(self.model.lab_result)
                .filter(self.model.lab_result.has(patient_id=patient_id))
                .options(joinedload(self.model.lab_result))
            )

        return (
            query.order_by(self.model.status.desc(), self.model.test_name.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_critical_results(
        self,
        db: Session,
        *,
        lab_result_id: Optional[int] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[LabTestComponent]:
        """Get all critical test results"""
        query = db.query(self.model).filter(self.model.status == "critical")

        if lab_result_id:
            query = query.filter(self.model.lab_result_id == lab_result_id)

        return (
            query.order_by(self.model.created_at.desc()).offset(skip).limit(limit).all()
        )

    def search_components(
        self,
        db: Session,
        *,
        query_text: str,
        lab_result_id: Optional[int] = None,
        patient_id: Optional[int] = None,
        category: Optional[str] = None,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[LabTestComponent]:
        """Search test components by name, abbreviation, or test code"""
        # Escape SQL wildcards to prevent DoS via slow queries
        escaped_query = query_text.replace("%", r"\%").replace("_", r"\_")

        search_filter = or_(
            self.model.test_name.ilike(f"%{escaped_query}%", escape="\\"),
            self.model.abbreviation.ilike(f"%{escaped_query}%", escape="\\"),
            self.model.test_code.ilike(f"%{escaped_query}%", escape="\\"),
        )

        query_obj = db.query(self.model).filter(search_filter)

        if lab_result_id:
            query_obj = query_obj.filter(self.model.lab_result_id == lab_result_id)

        if patient_id:
            # Join with lab_results table to filter by patient_id and eager load to prevent N+1
            query_obj = (
                query_obj.join(self.model.lab_result)
                .filter(self.model.lab_result.has(patient_id=patient_id))
                .options(joinedload(self.model.lab_result))
            )

        if category:
            query_obj = query_obj.filter(self.model.category == category.lower())

        if status:
            query_obj = query_obj.filter(self.model.status == status.lower())

        return (
            query_obj.order_by(self.model.test_name.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_legacy_components(
        self,
        db: Session,
        *,
        patient_id: int,
        test_name: Optional[str] = None,
        date_from: Optional[Any] = None,
        date_to: Optional[Any] = None,
        unit: Optional[str] = None,
    ) -> List[LegacyLabComponent]:
        """Pseudo-components for a patient's legacy (component-less) LabResults.

        With test_name, only those in that test's trend: the result is in the trend
        of the name it is grouped under (canonical_test_name, else its own name) and,
        as it always was, in the trend named by its own recorded name (#1014, #1425).
        Without it, all of them. unit, date_from and date_to scope the results like
        the component query in get_by_patient_and_test_name; a result without a unit
        is also in the trend of its trend_unit.

        A LabResult has no canonical_test_name of its own, and its trend_unit depends
        on the patient's other readings, so both are derived per row over all of the
        patient's legacy results and the filters are applied afterwards, here and not
        in SQL - the same derivation /all uses, so a result is in the trend of the
        card it is shown under.
        """
        results = (
            db.query(LabResult)
            .filter(
                and_(
                    LabResult.patient_id == patient_id,
                    _has_legacy_result(LabResult.value, LabResult.labs_result),
                    ~LabResult.test_components.any(),
                )
            )
            .all()
        )
        components = _synthesize_legacy_components(db, patient_id, results)

        if unit is not None:
            components = [
                c
                for c in components
                if _unit_matches(c.unit, unit)
                or (c.trend_unit and _unit_matches(c.trend_unit, unit))
            ]
        if date_from or date_to:
            in_range = []
            for c in components:
                recorded = _recorded_date(c)
                if recorded is None:
                    continue
                if date_from and recorded < date_from:
                    continue
                if date_to and recorded > date_to:
                    continue
                in_range.append(c)
            components = in_range

        if test_name is None:
            return components

        wanted_name = _normalized_test_name(test_name)
        return [
            c
            for c in components
            if wanted_name
            in (
                _normalized_test_name(c.canonical_test_name or c.test_name),
                _normalized_test_name(c.test_name),
            )
        ]

    def get_by_patient_and_test_name(
        self,
        db: Session,
        *,
        patient_id: int,
        test_name: str,
        date_from: Optional[Any] = None,
        date_to: Optional[Any] = None,
        limit: Optional[int] = None,
        unit: Optional[str] = None,
    ) -> List[Any]:
        """
        Get all test components for a patient by test name (case-insensitive).

        Exclusive matching ensures each component appears in only one trend:
        - Components with a non-empty canonical_test_name: match only on canonical_test_name
        - Components with NULL, empty, or whitespace-only canonical_test_name: match only on exact test_name (normalized)

        Empty / whitespace-only canonical_test_name is treated as equivalent to
        NULL here. The sync service (test_library_sync) writes "" to mark
        components it processed without finding a library match; those
        components should still group by test_name.

        Unit filter semantics:
        - None: no unit filter (legacy behavior, all units merged).
        - Non-empty string: case-insensitive, whitespace-trimmed match on unit.
        - Empty string: match rows where unit is NULL or empty after trimming.

        Date filtering prefers lab_result.completed_date, falls back to created_at.
        """
        query = (
            db.query(self.model)
            .join(self.model.lab_result)
            .filter(
                and_(
                    self.model.lab_result.has(patient_id=patient_id),
                    or_(
                        and_(
                            self.model.canonical_test_name.isnot(None),
                            func.trim(self.model.canonical_test_name) != "",
                            func.lower(
                                func.rtrim(
                                    func.trim(self.model.canonical_test_name), ",;: "
                                )
                            )
                            == func.lower(test_name.strip().rstrip(",;: ")),
                        ),
                        and_(
                            or_(
                                self.model.canonical_test_name.is_(None),
                                func.trim(self.model.canonical_test_name) == "",
                            ),
                            func.lower(func.rtrim(self.model.test_name, ",;: "))
                            == func.lower(test_name.rstrip(",;: ")),
                        ),
                    ),
                )
            )
        )

        query = apply_unit_filter(query, self.model.unit, unit)

        # A result with no completed date is dated by when it was created
        no_completed_date = LabResult.completed_date.is_(None)
        if date_from:
            query = query.filter(
                or_(
                    LabResult.completed_date >= date_from,
                    and_(
                        no_completed_date,
                        self.model.created_at >= facility_day_start_utc(date_from),
                    ),
                )
            )
        if date_to:
            query = query.filter(
                or_(
                    LabResult.completed_date <= date_to,
                    and_(
                        no_completed_date,
                        self.model.created_at < facility_next_day_start_utc(date_to),
                    ),
                )
            )

        recorded_date_sort_expr = _recorded_date_sort_expr(
            LabResult.completed_date, self.model.created_at
        )
        if limit:
            query = query.order_by(recorded_date_sort_expr).limit(limit)
        components = query.options(joinedload(self.model.lab_result)).all()

        legacy_components = self.get_legacy_components(
            db,
            patient_id=patient_id,
            test_name=test_name,
            date_from=date_from,
            date_to=date_to,
            unit=unit,
        )

        merged = list(components) + legacy_components
        merged.sort(key=_component_sort_date, reverse=True)

        if limit:
            merged = merged[:limit]

        return merged

    def get_all_for_patient(
        self, db: Session, *, patient_id: int, limit: int = 2000
    ) -> List[Any]:
        """Get all test components for a patient with parent lab result loaded.

        Also synthesizes pseudo-components for "legacy" LabResults — orders with
        no LabTestComponent children that carry a result directly on their own
        flat value/unit/ref_range fields, or just a normal/abnormal interpretation
        with no value — so they appear in the same list (#1014, #1025).
        """
        sort_expr = _recorded_date_sort_expr(
            LabResult.completed_date, self.model.created_at
        )
        components = (
            db.query(self.model)
            .join(self.model.lab_result)
            .filter(LabResult.patient_id == patient_id)
            .options(joinedload(self.model.lab_result))
            .order_by(sort_expr)
            .limit(limit)
            .all()
        )

        legacy_sort_expr = _recorded_date_sort_expr(
            LabResult.completed_date, LabResult.created_at
        )
        legacy_results = (
            db.query(LabResult)
            .filter(
                LabResult.patient_id == patient_id,
                _has_legacy_result(LabResult.value, LabResult.labs_result),
                ~LabResult.test_components.any(),
            )
            .order_by(legacy_sort_expr)
            .limit(limit)
            .all()
        )

        merged = list(components) + _synthesize_legacy_components(
            db, patient_id, legacy_results
        )
        merged.sort(key=_component_sort_date, reverse=True)

        return merged[:limit]

    def bulk_create(
        self, db: Session, *, obj_in: LabTestComponentBulkCreate
    ) -> List[LabTestComponent]:
        """Create multiple test components in bulk"""
        db_objects = []

        for component_data in obj_in.components:
            # Set the lab_result_id from the bulk operation
            component_data.lab_result_id = obj_in.lab_result_id
            db_obj = self.model(**component_data.model_dump())
            db_objects.append(db_obj)

        db.add_all(db_objects)
        db.commit()

        for db_obj in db_objects:
            db.refresh(db_obj)

        return db_objects

    def update_display_order(
        self, db: Session, *, lab_result_id: int, component_orders: List[Dict[str, int]]
    ) -> List[LabTestComponent]:
        """
        Update display order for multiple components
        component_orders should be list of {"id": component_id, "order": display_order}
        """
        updated_components = []

        for order_data in component_orders:
            component = self.get(db, order_data["id"])
            if component and component.lab_result_id == lab_result_id:
                component.display_order = order_data["order"]
                updated_components.append(component)

        db.commit()

        for component in updated_components:
            db.refresh(component)

        return updated_components

    def delete_by_lab_result(self, db: Session, *, lab_result_id: int) -> int:
        """Delete all test components for a specific lab result"""
        deleted_count = (
            db.query(self.model)
            .filter(self.model.lab_result_id == lab_result_id)
            .delete()
        )
        db.commit()
        return deleted_count

    def get_unique_test_names(self, db: Session, *, limit: int = 100) -> List[str]:
        """Get list of unique test names for autocomplete/suggestions"""
        results = (
            db.query(self.model.test_name)
            .distinct()
            .order_by(self.model.test_name.asc())
            .limit(limit)
            .all()
        )
        return [result[0] for result in results]

    def get_unique_abbreviations(self, db: Session, *, limit: int = 100) -> List[str]:
        """Get list of unique abbreviations for autocomplete/suggestions"""
        results = (
            db.query(self.model.abbreviation)
            .filter(self.model.abbreviation.isnot(None))
            .distinct()
            .order_by(self.model.abbreviation.asc())
            .limit(limit)
            .all()
        )
        return [result[0] for result in results]

    def get_component_catalog(
        self,
        db: Session,
        *,
        patient_id: int,
        search: Optional[str] = None,
        category: Optional[str] = None,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 200,
    ) -> Dict[str, Any]:
        """
        Build an aggregated catalog of unique test components across all lab results
        for a patient. Groups by normalized test name and returns the latest reading
        plus trend direction for each unique test.
        """
        from app.models.labs import LabResult
        from app.utils.trend_statistics import compute_trend_direction

        query = (
            db.query(self.model)
            .join(self.model.lab_result)
            .filter(LabResult.patient_id == patient_id)
            .options(joinedload(self.model.lab_result))
        )

        if search:
            escaped_search = search.replace("%", r"\%").replace("_", r"\_")
            query = query.filter(
                or_(
                    self.model.test_name.ilike(f"%{escaped_search}%", escape="\\"),
                    self.model.abbreviation.ilike(f"%{escaped_search}%", escape="\\"),
                )
            )

        if category:
            query = query.filter(self.model.category == category.lower())

        # Order by completed_date desc so first item per group is the latest
        query = query.order_by(
            _recorded_date_sort_expr(LabResult.completed_date, self.model.created_at)
        )

        components = query.all()

        groups: Dict[tuple, list] = {}
        for comp in components:
            name_key = (
                comp.canonical_test_name.lower()
                if comp.canonical_test_name
                else comp.test_name.strip().rstrip(",;: ").lower()
            )
            unit_key = (comp.unit or "").strip().lower()
            groups.setdefault((name_key, unit_key), []).append(comp)

        # Build catalog entries
        from app.schemas.lab_test_component import ComponentCatalogEntry

        STATUS_SORT_ORDER = {
            "critical": 0,
            "abnormal": 1,
            "high": 2,
            "low": 3,
            "borderline": 4,
            "normal": 5,
        }

        entries: List[ComponentCatalogEntry] = []
        for _key, group in groups.items():
            latest = group[0]
            latest_date = None
            if latest.lab_result and latest.lab_result.completed_date:
                latest_date = str(latest.lab_result.completed_date)
            elif latest.created_at:
                latest_date = str(latest.created_at.date())

            # Compute trend from values (most-recent first -> reverse for chronological)
            result_type = latest.result_type or "quantitative"
            trend = "stable"
            if result_type == "quantitative":
                values = [c.value for c in group if c.value is not None]
                if len(values) >= 3:
                    trend = compute_trend_direction(list(reversed(values)))
            else:
                # Qualitative trend based on abnormal rate shift
                if len(group) >= 4:
                    mid = len(group) // 2
                    recent_abnormal = sum(
                        1 for c in group[:mid] if c.status != "normal"
                    )
                    older_abnormal = sum(1 for c in group[mid:] if c.status != "normal")
                    recent_rate = recent_abnormal / mid
                    older_rate = older_abnormal / (len(group) - mid)
                    if recent_rate > older_rate + 0.15:
                        trend = "worsening"
                    elif recent_rate < older_rate - 0.15:
                        trend = "improving"

            # Use canonical_test_name for trend matching when available,
            # mirroring the exclusive matching logic in get_by_patient_and_test_name
            trend_name = (
                latest.canonical_test_name
                if latest.canonical_test_name
                else latest.test_name.strip().rstrip(",;: ")
            )

            entry = ComponentCatalogEntry(
                test_name=latest.test_name.strip(),
                trend_test_name=trend_name,
                abbreviation=latest.abbreviation,
                latest_value=latest.value,
                latest_qualitative_value=latest.qualitative_value,
                unit=latest.unit,
                status=latest.status,
                category=latest.category,
                result_type=result_type,
                reading_count=len(group),
                trend_direction=trend,
                latest_date=latest_date,
                ref_range_min=latest.ref_range_min,
                ref_range_max=latest.ref_range_max,
                ref_range_text=latest.ref_range_text,
            )
            entries.append(entry)

        # Post-aggregation status filter
        if status:
            status_lower = status.lower()
            entries = [e for e in entries if e.status == status_lower]

        # Sort: critical/abnormal first, then alphabetical
        def sort_key(e: ComponentCatalogEntry):
            return (
                STATUS_SORT_ORDER.get(e.status or "", 6),
                (e.test_name or "").lower(),
            )

        entries.sort(key=sort_key)

        total = len(entries)
        paginated = entries[skip : skip + limit]

        return {"items": paginated, "total": total}

    def get_statistics_by_lab_result(
        self, db: Session, *, lab_result_id: int
    ) -> Dict[str, Any]:
        """Get statistics for test components in a lab result"""
        components = self.get_by_lab_result(db, lab_result_id=lab_result_id)

        total_count = len(components)
        status_counts = {}
        category_counts = {}

        for component in components:
            # Count by status
            status = component.status or "unknown"
            status_counts[status] = status_counts.get(status, 0) + 1

            # Count by category
            category = component.category or "other"
            category_counts[category] = category_counts.get(category, 0) + 1

        return {
            "total_components": total_count,
            "status_breakdown": status_counts,
            "category_breakdown": category_counts,
            "abnormal_count": sum(
                count
                for status, count in status_counts.items()
                if status in ["high", "low", "critical", "abnormal"]
            ),
            "critical_count": status_counts.get("critical", 0),
            "normal_count": status_counts.get("normal", 0),
        }


# Create instance of the CRUD class
lab_test_component = CRUDLabTestComponent()
