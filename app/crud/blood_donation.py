"""CRUD operations for Blood Donations."""

from datetime import date
from typing import Any, Dict, List, Optional, Tuple, Union

from sqlalchemy.orm import Session, selectinload

from app.core.http.error_handling import ValidationException
from app.crud.base import CRUDBase
from app.crud.base_tags import TagFilterMixin
from app.models.models import BloodDonation
from app.schemas.blood_donation import (
    BloodDonationCreate,
    BloodDonationUpdate,
    validate_bp_order,
)
from app.services.blood_donation_vitals import sync_donation_reading


class CRUDBloodDonation(
    CRUDBase[BloodDonation, BloodDonationCreate, BloodDonationUpdate],
    TagFilterMixin,
):
    """Blood donation CRUD operations, always ordered newest first.

    Saving a donation also saves its blood pressure and temperature as a linked
    Vitals reading (see ``app.services.blood_donation_vitals``).
    """

    def _newest_first(self):
        return (
            self.model.donation_date.desc(),
            self.model.id.desc(),
        )

    def get_by_patient(
        self,
        db: Session,
        *,
        patient_id: int,
        skip: int = 0,
        limit: int = 100,
        donation_type: Optional[str] = None,
        tags: Optional[List[str]] = None,
        tag_match_all: bool = False,
    ) -> List[BloodDonation]:
        """Retrieve donations for a patient, newest first, optionally tag-filtered."""
        # The response names each donation's reading: load them in one query
        query = (
            db.query(self.model)
            .options(selectinload(self.model.vitals_reading))
            .filter(self.model.patient_id == patient_id)
        )
        if donation_type:
            query = query.filter(self.model.donation_type == donation_type.lower())
        query = self._apply_tag_filter(query, tags=tags, tag_match_all=tag_match_all)
        return query.order_by(*self._newest_first()).offset(skip).limit(limit).all()

    def get_dates_and_types(
        self, db: Session, *, patient_id: int
    ) -> List[Tuple[date, str]]:
        """Return (donation_date, donation_type) of every donation of a patient."""
        rows = (
            db.query(self.model.donation_date, self.model.donation_type)
            .filter(self.model.patient_id == patient_id)
            .all()
        )
        return [(row.donation_date, row.donation_type) for row in rows]

    def _before_commit(self, db: Session, db_obj: BloodDonation) -> None:
        """Keep the donation's linked Vitals reading in step, in the same commit."""
        sync_donation_reading(db, db_obj)

    def update(
        self,
        db: Session,
        *,
        db_obj: BloodDonation,
        obj_in: Union[BloodDonationUpdate, Dict[str, Any]],
    ) -> BloodDonation:
        """Update a blood donation, re-validating the BP pair against the stored values."""
        # A partial update may carry only one of the pair; the schema can't check that.
        update_data = self._normalize_input(obj_in, exclude_unset=True)

        if "systolic_bp" in update_data or "diastolic_bp" in update_data:
            merged_systolic = update_data.get("systolic_bp", db_obj.systolic_bp)
            merged_diastolic = update_data.get("diastolic_bp", db_obj.diastolic_bp)
            try:
                validate_bp_order(merged_systolic, merged_diastolic)
            except ValueError as exc:
                raise ValidationException(
                    message="Validation failed for field 'blood_pressure'",
                    description=str(exc),
                    validation_errors=[f"blood_pressure: {exc}"],
                ) from exc

        return super().update(db, db_obj=db_obj, obj_in=obj_in)


blood_donation = CRUDBloodDonation(BloodDonation)
