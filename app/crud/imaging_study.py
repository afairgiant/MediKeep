"""CRUD operations for Imaging Studies."""

from typing import List, Optional, Tuple, Type

from sqlalchemy import and_
from sqlalchemy.orm import Session, load_only, selectinload

from app.core.database.row_locks import add_in_id_order
from app.crud.base import CRUDBase
from app.crud.base_tags import TagFilterMixin
from app.models.associations import (
    ImagingStudyCondition,
    ImagingStudyLabResult,
    ImagingStudyProcedure,
)
from app.models.base import Base
from app.models.clinical import Condition
from app.models.imaging import ImagingInstance, ImagingSeries, ImagingStudy
from app.models.labs import LabResult
from app.models.procedures import Procedure
from app.schemas.imaging_study import ImagingStudyLinkUpdate, ImagingStudyUpdate


class CRUDImagingStudy(
    CRUDBase[ImagingStudy, ImagingStudyUpdate, ImagingStudyUpdate],
    TagFilterMixin,
):
    """Imaging study CRUD; studies are created by the import service, not here."""

    def get_by_patient(
        self,
        db: Session,
        *,
        patient_id: int,
        skip: int = 0,
        limit: int = 100,
        tags: Optional[List[str]] = None,
        tag_match_all: bool = False,
    ) -> List[ImagingStudy]:
        """Studies for a patient, newest study date first (undated last)."""
        query = db.query(self.model).filter(self.model.patient_id == patient_id)
        query = self._apply_tag_filter(query, tags=tags, tag_match_all=tag_match_all)
        return (
            query.order_by(
                self.model.study_date.desc().nulls_last(), self.model.id.desc()
            )
            .offset(skip)
            .limit(limit)
            .all()
        )

    def lock_for_update(self, db: Session, study_id: int) -> Optional[ImagingStudy]:
        """Lock the study's row until the transaction ends and return it reloaded.

        Call before moving the study or linking to it, then commit once.
        """
        return (
            db.query(self.model)
            .filter(self.model.id == study_id)
            .with_for_update()
            .populate_existing()
            .first()
        )

    def get_series_with_instances(
        self, db: Session, *, study_id: int
    ) -> List[ImagingSeries]:
        """All series of a study with the viewer's instance fields loaded, in series order."""
        return (
            db.query(ImagingSeries)
            .options(
                selectinload(ImagingSeries.instances).options(
                    load_only(
                        ImagingInstance.id,
                        ImagingInstance.series_id,
                        ImagingInstance.sop_instance_uid,
                        ImagingInstance.instance_number,
                        ImagingInstance.rows,
                        ImagingInstance.cols,
                        ImagingInstance.number_of_frames,
                    )
                )
            )
            .filter(ImagingSeries.study_id == study_id)
            .order_by(ImagingSeries.series_number.asc().nulls_last(), ImagingSeries.id)
            .all()
        )

    def get_instance_with_patient(
        self, db: Session, *, study_id: int, instance_id: int
    ) -> Optional[Tuple[ImagingInstance, int]]:
        """The instance and its study's patient_id, only when it belongs to the study."""
        return (
            db.query(ImagingInstance, ImagingStudy.patient_id)
            .join(ImagingSeries, ImagingInstance.series_id == ImagingSeries.id)
            .join(ImagingStudy, ImagingSeries.study_id == ImagingStudy.id)
            .filter(
                ImagingInstance.id == instance_id,
                ImagingStudy.id == study_id,
            )
            .first()
        )


class CRUDImagingStudyLink(
    CRUDBase[Base, ImagingStudyLinkUpdate, ImagingStudyLinkUpdate]
):
    """CRUD for a note-only imaging study link junction table.

    One instance per linked record type. ``entity_model``/``entity_fk`` name the
    linked record's model and the junction column pointing at it.
    """

    def __init__(
        self, link_model: Type[Base], entity_model: Type[Base], entity_fk: str
    ):
        super().__init__(link_model)
        self.entity_model = entity_model
        self.entity_fk = entity_fk

    def _entity_col(self):
        return getattr(self.model, self.entity_fk)

    def get_by_study_with_details(self, db: Session, *, imaging_study_id: int) -> List:
        """Return (link, record) tuples for a study in one query."""
        return (
            db.query(self.model, self.entity_model)
            .join(self.entity_model, self._entity_col() == self.entity_model.id)
            .filter(self.model.imaging_study_id == imaging_study_id)
            .order_by(self.model.id)
            .all()
        )

    def get_by_entity_with_details(self, db: Session, *, entity_id: int) -> List:
        """Return (link, study) tuples for a record in one query, newest study first."""
        return (
            db.query(self.model, ImagingStudy)
            .join(ImagingStudy, self.model.imaging_study_id == ImagingStudy.id)
            .filter(self._entity_col() == entity_id)
            .order_by(ImagingStudy.study_date.desc().nulls_last(), self.model.id)
            .all()
        )

    def get_by_study_and_entity(
        self, db: Session, *, imaging_study_id: int, entity_id: int
    ) -> Optional[Base]:
        return (
            db.query(self.model)
            .filter(
                and_(
                    self.model.imaging_study_id == imaging_study_id,
                    self._entity_col() == entity_id,
                )
            )
            .first()
        )

    def _new_link(
        self, imaging_study_id: int, entity_id: int, relevance_note: Optional[str]
    ) -> Base:
        return self.model(
            imaging_study_id=imaging_study_id,
            relevance_note=relevance_note,
            **{self.entity_fk: entity_id},
        )

    def _create_pairs(
        self, db: Session, pairs: List[tuple], relevance_note: Optional[str]
    ) -> List[Base]:
        """Create (imaging_study_id, entity_id) links in one commit, skipping pairs already linked."""
        created = []
        for owner_id, entity_id in pairs:
            if self.get_by_study_and_entity(
                db, imaging_study_id=owner_id, entity_id=entity_id
            ):
                continue
            obj = self._new_link(owner_id, entity_id, relevance_note)
            created.append(obj)
        if created:
            add_in_id_order(db, created, "imaging_study_id", self.entity_fk)
            db.commit()
            for obj in created:
                db.refresh(obj)
        return created

    def create_link(
        self,
        db: Session,
        *,
        imaging_study_id: int,
        entity_id: int,
        relevance_note: Optional[str] = None,
    ) -> Base:
        obj = self._new_link(imaging_study_id, entity_id, relevance_note)
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    def create_bulk(
        self,
        db: Session,
        *,
        imaging_study_id: int,
        entity_ids: List[int],
        relevance_note: Optional[str] = None,
    ) -> List[Base]:
        """Create links, skipping pairs that are already linked."""
        return self._create_pairs(
            db,
            [(imaging_study_id, entity_id) for entity_id in entity_ids],
            relevance_note,
        )

    def create_bulk_for_entity(
        self,
        db: Session,
        *,
        entity_id: int,
        imaging_study_ids: List[int],
        relevance_note: Optional[str] = None,
    ) -> List[Base]:
        """Link one record to several studies in one commit, skipping pairs already linked."""
        return self._create_pairs(
            db,
            [(owner_id, entity_id) for owner_id in imaging_study_ids],
            relevance_note,
        )


imaging_study = CRUDImagingStudy(ImagingStudy)
imaging_study_procedure = CRUDImagingStudyLink(
    ImagingStudyProcedure, Procedure, "procedure_id"
)
imaging_study_condition = CRUDImagingStudyLink(
    ImagingStudyCondition, Condition, "condition_id"
)
imaging_study_lab_result = CRUDImagingStudyLink(
    ImagingStudyLabResult, LabResult, "lab_result_id"
)
