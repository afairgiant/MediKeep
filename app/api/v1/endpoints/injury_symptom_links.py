"""
Routes shared by the links injuries and symptoms have with other records.

The injury or symptom owns each link: it is created, changed and removed on its
routes. The other record only lists them (``register_record_injury_symptom_routes``).
"""

from typing import Any, Callable, List, Type

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api import deps
from app.api.deps import NotFoundException
from app.api.v1.endpoints.utils import handle_not_found, verify_patient_ownership
from app.core.http.error_handling import handle_database_errors
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_data_access
from app.models.models import (
    Condition,
    Injury,
    InjuryCondition,
    InjuryMedication,
    InjuryProcedure,
    InjuryTreatment,
    Medication,
    Procedure,
    Symptom,
    SymptomCondition,
    SymptomMedication,
    SymptomTreatment,
    Treatment,
    User,
)
from app.schemas.injury_symptom_links import RecordInjuryLink, RecordSymptomLink

logger = get_logger(__name__, "app")

# Record type -> (model, name in messages, injury link model, symptom link model)
RECORD_TYPES = {
    "conditions": (Condition, "Condition", InjuryCondition, SymptomCondition),
    "medications": (Medication, "Medication", InjuryMedication, SymptomMedication),
    "procedures": (Procedure, "Procedure", InjuryProcedure, None),
    "treatments": (Treatment, "Treatment", InjuryTreatment, SymptomTreatment),
}


def linked_rows(
    db: Session,
    link_model: Type,
    target_model: Type,
    *,
    target_column: str,
    owner_column: str,
    owner_id: int,
    patient_id: int,
) -> list:
    """(link, linked record) pairs of one record, only those of the same patient."""
    return (
        db.query(link_model, target_model)
        .join(target_model, target_model.id == getattr(link_model, target_column))
        .filter(
            getattr(link_model, owner_column) == owner_id,
            target_model.patient_id == patient_id,
        )
        .order_by(link_model.id)
        .all()
    )


def update_owned_link(
    *,
    db: Session,
    request: Request,
    owner_crud: Any,
    owner_id: int,
    owner_label: str,
    find_link: Callable[[], Any],
    link_crud: Any,
    link_in: BaseModel,
    model_name: str,
    not_found_message: str,
    current_user: User,
    current_user_patient_id: int,
) -> Any:
    """Change one of an injury's or symptom's links."""
    with handle_database_errors(request=request):
        owner = owner_crud.get(db, id=owner_id)
        handle_not_found(owner, owner_label, request)
        verify_patient_ownership(
            owner,
            current_user_patient_id,
            owner_label.lower(),
            db=db,
            current_user=current_user,
            permission="edit",
        )

        link = find_link()
        if not link:
            raise NotFoundException(
                resource=model_name, message=not_found_message, request=request
            )
        link = link_crud.update(db, db_obj=link, obj_in=link_in)

        log_data_access(
            logger,
            request,
            current_user.id,
            "update",
            model_name,
            record_id=link.id,
            patient_id=owner.patient_id,
        )

        return link


def _injury_summary(injury: Injury) -> dict:
    return {
        "id": injury.id,
        "injury_name": injury.injury_name,
        "status": injury.status,
        "date_of_injury": injury.date_of_injury,
    }


def _symptom_summary(symptom: Symptom) -> dict:
    return {
        "id": symptom.id,
        "symptom_name": symptom.symptom_name,
        "status": symptom.status,
        "first_occurrence_date": symptom.first_occurrence_date,
    }


def _register_list(
    router: APIRouter,
    record_type: str,
    *,
    kind: str,
    link_model: Type,
    target_model: Type,
    response_model: Type[BaseModel],
    summary: Callable[[Any], dict],
) -> None:
    record_model, label, _, _ = RECORD_TYPES[record_type]
    record_column = f"{label.lower()}_id"
    target = target_model.__name__.lower()

    def list_links(
        request: Request,
        record_id: int,
        db: Session = Depends(deps.get_db),
        current_user_patient_id: int = Depends(deps.get_current_user_patient_id),
        current_user: User = Depends(deps.get_current_user),
    ) -> Any:
        with handle_database_errors(request=request):
            record = db.get(record_model, record_id)
            handle_not_found(record, label, request)
            verify_patient_ownership(
                record,
                current_user_patient_id,
                label.lower(),
                db=db,
                current_user=current_user,
            )

            rows = linked_rows(
                db,
                link_model,
                target_model,
                target_column=f"{target}_id",
                owner_column=record_column,
                owner_id=record_id,
                patient_id=record.patient_id,
            )
            log_data_access(
                logger,
                request,
                current_user.id,
                "read",
                link_model.__name__,
                record_id=record_id,
                patient_id=record.patient_id,
                count=len(rows),
            )
            return [
                {
                    "id": link.id,
                    f"{target}_id": linked.id,
                    "relevance_note": link.relevance_note,
                    "relationship_type": getattr(link, "relationship_type", None),
                    "created_at": link.created_at,
                    "updated_at": link.updated_at,
                    target: summary(linked),
                }
                for link, linked in rows
            ]

    router.add_api_route(
        f"/{{record_id}}/{kind}",
        list_links,
        methods=["GET"],
        response_model=List[response_model],
        name=f"list_{label.lower()}_{kind}",
        summary=f"List the {kind} linked to a {label.lower()}",
    )


def register_record_injury_symptom_routes(router: APIRouter, record_type: str) -> None:
    """Add ``GET /{id}/injuries`` and ``/{id}/symptoms`` to a record's router."""
    _, _, injury_link, symptom_link = RECORD_TYPES[record_type]
    _register_list(
        router,
        record_type,
        kind="injuries",
        link_model=injury_link,
        target_model=Injury,
        response_model=RecordInjuryLink,
        summary=_injury_summary,
    )
    if symptom_link:
        _register_list(
            router,
            record_type,
            kind="symptoms",
            link_model=symptom_link,
            target_model=Symptom,
            response_model=RecordSymptomLink,
            summary=_symptom_summary,
        )
