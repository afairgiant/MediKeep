"""Shared route factory for note-only imaging study links.

A link joins an imaging study to a procedure, condition or lab result of the same patient
and can be created, listed, updated and deleted from either side:

- study side:  ``/imaging-studies/{id}/{type}``
- record side: ``/{type}/{id}/imaging-studies``

Visits link to studies through the encounter link routes instead (encounter_links.py).
"""

from dataclasses import dataclass
from typing import Any, List

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api import deps
from app.api.v1.endpoints.utils import handle_not_found, verify_patient_ownership
from app.core.http.error_handling import (
    BusinessLogicException,
    handle_database_errors,
)
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_data_access
from app.crud.imaging_study import (
    CRUDImagingStudyLink,
    imaging_study,
    imaging_study_condition,
    imaging_study_lab_result,
    imaging_study_procedure,
)
from app.models.models import User
from app.schemas.imaging_study import (
    ImagingStudyLinkBulkCreate,
    ImagingStudyLinkCreate,
    ImagingStudyLinkResponse,
    ImagingStudyLinkUpdate,
    RecordImagingStudyLinkBulkCreate,
    RecordImagingStudyLinkCreate,
)

logger = get_logger(__name__, "app")


@dataclass(frozen=True)
class ImagingStudyLinkConfig:
    """Describes one record type an imaging study links to."""

    path: str  # URL segment, e.g. "procedures"
    label: str  # Human-readable singular name for messages
    crud: CRUDImagingStudyLink
    name_attr: str  # Display name column on the linked model
    date_attr: str  # Display date column on the linked model
    status_attr: str = "status"


IMAGING_STUDY_LINK_CONFIGS = {
    "procedures": ImagingStudyLinkConfig(
        "procedures", "Procedure", imaging_study_procedure, "procedure_name", "date"
    ),
    "conditions": ImagingStudyLinkConfig(
        "conditions", "Condition", imaging_study_condition, "diagnosis", "onset_date"
    ),
    "lab-results": ImagingStudyLinkConfig(
        "lab-results",
        "Lab result",
        imaging_study_lab_result,
        "test_name",
        "completed_date",
    ),
}


def _serialize(config: ImagingStudyLinkConfig, link, entity, db_study) -> dict:
    """Build the response dict from a link row, its record and its study."""
    return {
        "id": link.id,
        "imaging_study_id": link.imaging_study_id,
        "entity_id": getattr(link, config.crud.entity_fk),
        "relevance_note": link.relevance_note,
        "created_at": link.created_at,
        "updated_at": link.updated_at,
        "entity_name": getattr(entity, config.name_attr, None),
        "entity_date": getattr(entity, config.date_attr, None),
        "entity_status": getattr(entity, config.status_attr, None),
        "imaging_study_name": db_study.display_name,
        "imaging_study_date": db_study.study_date,
    }


def _get_study(
    db,
    request,
    imaging_study_id,
    current_user_patient_id,
    current_user,
    permission,
    lock=False,
):
    """The accessible study; with lock, its row stays locked until the link is saved."""
    db_study = (
        imaging_study.lock_for_update(db, imaging_study_id)
        if lock
        else imaging_study.get(db, id=imaging_study_id)
    )
    handle_not_found(db_study, "ImagingStudy", request)
    verify_patient_ownership(
        db_study,
        current_user_patient_id,
        "imaging study",
        db=db,
        current_user=current_user,
        permission=permission,
    )
    return db_study


def _get_entity(
    db, request, config, entity_id, current_user_patient_id, current_user, permission
):
    entity = db.get(config.crud.entity_model, entity_id)
    handle_not_found(entity, config.label, request)
    verify_patient_ownership(
        entity,
        current_user_patient_id,
        config.label.lower(),
        db=db,
        current_user=current_user,
        permission=permission,
    )
    return entity


def _require_same_patient(request, config, entity, db_study):
    if entity.patient_id != db_study.patient_id:
        raise BusinessLogicException(
            message=(
                f"Cannot link {config.label.lower()} that doesn't belong to "
                "the same patient"
            ),
            request=request,
        )


def _log(request, user, operation, config, link_id, db_study):
    log_data_access(
        logger,
        request,
        user.id,
        operation,
        f"ImagingStudy{config.label}Link",
        record_id=link_id,
        patient_id=db_study.patient_id,
    )


def _get_link(
    db, request, config, relationship_id, *, imaging_study_id=None, entity_id=None
):
    """Fetch a link and confirm it belongs to the study/record in the path."""
    link = config.crud.get(db, id=relationship_id)
    handle_not_found(link, f"Imaging study {config.label.lower()} link", request)
    if imaging_study_id is not None and link.imaging_study_id != imaging_study_id:
        raise BusinessLogicException(
            message="Relationship does not belong to this imaging study",
            request=request,
        )
    if entity_id is not None and getattr(link, config.crud.entity_fk) != entity_id:
        raise BusinessLogicException(
            message=f"Relationship does not belong to this {config.label.lower()}",
            request=request,
        )
    return link


def _create_one(db, request, config, db_study, entity, note):
    if config.crud.get_by_study_and_entity(
        db, imaging_study_id=db_study.id, entity_id=entity.id
    ):
        raise BusinessLogicException(
            message=(
                f"This {config.label.lower()} is already linked to this imaging study"
            ),
            request=request,
        )
    return config.crud.create_link(
        db, imaging_study_id=db_study.id, entity_id=entity.id, relevance_note=note
    )


def register_imaging_study_link_routes(router: APIRouter) -> None:
    """Add the per-study (study side) routes for every configured type."""
    for config in IMAGING_STUDY_LINK_CONFIGS.values():
        _register_study_routes(router, config)


def register_record_imaging_study_routes(router: APIRouter, config_key: str) -> None:
    """Add the ``/{id}/imaging-studies`` (record side) routes to a record's router."""
    _register_record_routes(router, IMAGING_STUDY_LINK_CONFIGS[config_key])


def _register_study_routes(router: APIRouter, config: ImagingStudyLinkConfig) -> None:
    base = f"/{{imaging_study_id}}/{config.path}"
    lower = config.label.lower()

    def list_links(
        request: Request,
        imaging_study_id: int,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            db_study = _get_study(
                db,
                request,
                imaging_study_id,
                current_user_patient_id,
                current_user,
                "view",
            )
            rows = config.crud.get_by_study_with_details(
                db, imaging_study_id=imaging_study_id
            )
            # The study can move to another patient between the access check and this read
            return [
                _serialize(config, link, ent, db_study)
                for link, ent in rows
                if ent.patient_id == db_study.patient_id
            ]

    def create_link(
        request: Request,
        imaging_study_id: int,
        link_in: ImagingStudyLinkCreate,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            db_study = _get_study(
                db,
                request,
                imaging_study_id,
                current_user_patient_id,
                current_user,
                "edit",
                lock=True,
            )
            entity = _get_entity(
                db,
                request,
                config,
                link_in.entity_id,
                current_user_patient_id,
                current_user,
                "view",
            )
            _require_same_patient(request, config, entity, db_study)
            link = _create_one(
                db, request, config, db_study, entity, link_in.relevance_note
            )
            _log(request, current_user, "create", config, link.id, db_study)
            return _serialize(config, link, entity, db_study)

    def bulk_create_links(
        request: Request,
        imaging_study_id: int,
        bulk_in: ImagingStudyLinkBulkCreate,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            db_study = _get_study(
                db,
                request,
                imaging_study_id,
                current_user_patient_id,
                current_user,
                "edit",
                lock=True,
            )
            entities = {}
            for entity_id in bulk_in.entity_ids:
                entity = _get_entity(
                    db,
                    request,
                    config,
                    entity_id,
                    current_user_patient_id,
                    current_user,
                    "view",
                )
                _require_same_patient(request, config, entity, db_study)
                entities[entity_id] = entity
            created = config.crud.create_bulk(
                db,
                imaging_study_id=imaging_study_id,
                entity_ids=bulk_in.entity_ids,
                relevance_note=bulk_in.relevance_note,
            )
            for link in created:
                _log(request, current_user, "create", config, link.id, db_study)
            return [
                _serialize(
                    config,
                    link,
                    entities[getattr(link, config.crud.entity_fk)],
                    db_study,
                )
                for link in created
            ]

    def update_link(
        request: Request,
        imaging_study_id: int,
        relationship_id: int,
        link_in: ImagingStudyLinkUpdate,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            db_study = _get_study(
                db,
                request,
                imaging_study_id,
                current_user_patient_id,
                current_user,
                "edit",
            )
            link = _get_link(
                db, request, config, relationship_id, imaging_study_id=imaging_study_id
            )
            updated = config.crud.update(db, db_obj=link, obj_in=link_in)
            entity = db.get(
                config.crud.entity_model, getattr(updated, config.crud.entity_fk)
            )
            _log(request, current_user, "update", config, updated.id, db_study)
            return _serialize(config, updated, entity, db_study)

    def delete_link(
        request: Request,
        imaging_study_id: int,
        relationship_id: int,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            db_study = _get_study(
                db,
                request,
                imaging_study_id,
                current_user_patient_id,
                current_user,
                "edit",
            )
            _get_link(
                db, request, config, relationship_id, imaging_study_id=imaging_study_id
            )
            config.crud.delete(db, id=relationship_id)
            _log(request, current_user, "delete", config, relationship_id, db_study)
            return {"message": f"Imaging study {lower} link deleted successfully"}

    response_list = List[ImagingStudyLinkResponse]
    router.add_api_route(
        base, list_links, methods=["GET"], response_model=response_list
    )
    router.add_api_route(
        base, create_link, methods=["POST"], response_model=ImagingStudyLinkResponse
    )
    router.add_api_route(
        f"{base}/bulk",
        bulk_create_links,
        methods=["POST"],
        response_model=response_list,
    )
    router.add_api_route(
        f"{base}/{{relationship_id}}",
        update_link,
        methods=["PUT"],
        response_model=ImagingStudyLinkResponse,
    )
    router.add_api_route(f"{base}/{{relationship_id}}", delete_link, methods=["DELETE"])


def _register_record_routes(router: APIRouter, config: ImagingStudyLinkConfig) -> None:
    base = "/{entity_id}/imaging-studies"
    lower = config.label.lower()

    def list_links(
        request: Request,
        entity_id: int,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            entity = _get_entity(
                db,
                request,
                config,
                entity_id,
                current_user_patient_id,
                current_user,
                "view",
            )
            rows = config.crud.get_by_entity_with_details(db, entity_id=entity_id)
            # A study can move to another patient between the access check and this read
            return [
                _serialize(config, link, entity, study)
                for link, study in rows
                if study.patient_id == entity.patient_id
            ]

    def _get_same_patient_study(
        db, request, entity, imaging_study_id, current_user_patient_id, current_user
    ):
        db_study = _get_study(
            db,
            request,
            imaging_study_id,
            current_user_patient_id,
            current_user,
            "view",
            lock=True,
        )
        _require_same_patient(request, config, entity, db_study)
        return db_study

    def create_link(
        request: Request,
        entity_id: int,
        link_in: RecordImagingStudyLinkCreate,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            entity = _get_entity(
                db,
                request,
                config,
                entity_id,
                current_user_patient_id,
                current_user,
                "edit",
            )
            db_study = _get_same_patient_study(
                db,
                request,
                entity,
                link_in.imaging_study_id,
                current_user_patient_id,
                current_user,
            )
            link = _create_one(
                db, request, config, db_study, entity, link_in.relevance_note
            )
            _log(request, current_user, "create", config, link.id, db_study)
            return _serialize(config, link, entity, db_study)

    def bulk_create_links(
        request: Request,
        entity_id: int,
        bulk_in: RecordImagingStudyLinkBulkCreate,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            entity = _get_entity(
                db,
                request,
                config,
                entity_id,
                current_user_patient_id,
                current_user,
                "edit",
            )
            # Sorted, so concurrent requests lock studies in the same order
            studies = {
                imaging_study_id: _get_same_patient_study(
                    db,
                    request,
                    entity,
                    imaging_study_id,
                    current_user_patient_id,
                    current_user,
                )
                for imaging_study_id in sorted(set(bulk_in.imaging_study_ids))
            }
            # One commit, so the study locks are held until every link is saved
            created = config.crud.create_bulk_for_entity(
                db,
                entity_id=entity_id,
                imaging_study_ids=list(dict.fromkeys(bulk_in.imaging_study_ids)),
                relevance_note=bulk_in.relevance_note,
            )
            for link in created:
                db_study = studies[link.imaging_study_id]
                _log(request, current_user, "create", config, link.id, db_study)
            return [
                _serialize(config, link, entity, studies[link.imaging_study_id])
                for link in created
            ]

    def update_link(
        request: Request,
        entity_id: int,
        relationship_id: int,
        link_in: ImagingStudyLinkUpdate,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            entity = _get_entity(
                db,
                request,
                config,
                entity_id,
                current_user_patient_id,
                current_user,
                "edit",
            )
            link = _get_link(db, request, config, relationship_id, entity_id=entity_id)
            updated = config.crud.update(db, db_obj=link, obj_in=link_in)
            db_study = imaging_study.get(db, id=updated.imaging_study_id)
            _log(request, current_user, "update", config, updated.id, db_study)
            return _serialize(config, updated, entity, db_study)

    def delete_link(
        request: Request,
        entity_id: int,
        relationship_id: int,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            _get_entity(
                db,
                request,
                config,
                entity_id,
                current_user_patient_id,
                current_user,
                "edit",
            )
            link = _get_link(db, request, config, relationship_id, entity_id=entity_id)
            db_study = imaging_study.get(db, id=link.imaging_study_id)
            config.crud.delete(db, id=relationship_id)
            _log(request, current_user, "delete", config, relationship_id, db_study)
            return {"message": f"Imaging study {lower} link deleted successfully"}

    response_list = List[ImagingStudyLinkResponse]
    router.add_api_route(
        base, list_links, methods=["GET"], response_model=response_list
    )
    router.add_api_route(
        base, create_link, methods=["POST"], response_model=ImagingStudyLinkResponse
    )
    router.add_api_route(
        f"{base}/bulk",
        bulk_create_links,
        methods=["POST"],
        response_model=response_list,
    )
    router.add_api_route(
        f"{base}/{{relationship_id}}",
        update_link,
        methods=["PUT"],
        response_model=ImagingStudyLinkResponse,
    )
    router.add_api_route(f"{base}/{{relationship_id}}", delete_link, methods=["DELETE"])
