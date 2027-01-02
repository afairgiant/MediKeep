"""Row locks taken in one order, so that concurrent writes cannot deadlock.

The order is: the patient, then the rows under a record (those a delete removes or
clears), then the record. An account comes after the patient: an activity entry refers
to it, and takes it last. SQLite ignores row locks.
"""

from operator import attrgetter

from sqlalchemy import inspect, select
from sqlalchemy.orm import RelationshipDirection, Session

from app.models.patient import Patient


def _dependents(model: type) -> list:
    """(column, removed) for the rows a delete of the model deletes or clears itself.

    Sorted by table, which is the order they are locked in.
    """
    dependents = []
    for relationship in inspect(model).relationships:
        if (
            relationship.direction is not RelationshipDirection.ONETOMANY
            or relationship.passive_deletes
            or relationship.viewonly
        ):
            continue
        for _, column in relationship.local_remote_pairs:
            dependents.append((column, relationship.cascade.delete))
    return sorted(dependents, key=lambda item: (item[0].table.name, item[0].name))


def lock_for_delete(db: Session, model: type, record_id: int) -> None:
    """Lock the record's patient, what a delete of the record touches, then the record.

    Those are the rows the ORM deletes or clears ahead of the record. Left to the
    delete itself, they would be locked in whatever order it writes them, which can
    cross with an edit of one of them or with a second delete of the same record.
    Rows the database removes itself (passive_deletes) are locked after the record
    by every delete, so they are left to it.
    """
    owner = getattr(model, "patient_id", None)
    if owner is not None:
        # A patient delete holds the patient while it works through their records
        owned_by = select(owner).where(model.id == record_id).scalar_subquery()
        db.execute(
            select(Patient.id)
            .where(Patient.id == owned_by)
            .with_for_update(read=True, key_share=True)
        )
    for column, removed in _dependents(model):
        table = column.table
        db.execute(
            select(column)
            .where(column == record_id)
            .order_by(*table.primary_key.columns)
            # A row that is only cleared keeps its key, so those who point at it
            # need not be waited for
            .with_for_update(key_share=not removed)
        )
    db.execute(select(model.id).where(model.id == record_id).with_for_update())


def add_in_id_order(db: Session, rows: list, *columns: str) -> None:
    """Add new link rows so they are inserted in id order, whatever order was asked.

    Two requests making the same links the other way round would otherwise each
    wait for the other's unique key. rows itself keeps the request's order.
    """
    db.add_all(sorted(rows, key=attrgetter(*columns)))


def lock_patients_for_delete(db: Session, patient_ids: list[int]) -> None:
    """Lock patients about to be deleted, before anything of theirs is touched."""
    db.execute(
        select(Patient.id)
        .where(Patient.id.in_(patient_ids))
        .order_by(Patient.id)
        .with_for_update()
    )


def in_lock_order(models: dict) -> list:
    """The items of a {key: model} dict, in the order to lock rows of several of them.

    A model whose delete locks rows of another one here comes after it, as a delete
    locks those rows before the record.
    """
    tables = {model.__table__ for model in models.values()}

    def position(item):
        model = item[1]
        above = any(column.table in tables for column, _ in _dependents(model))
        return above, model.__table__.name

    return sorted(models.items(), key=position)


def lock_user_patients(db: Session, user_id: int) -> None:
    """Lock a user's patients before changing records of several of them.

    A delete of one, or of the account, then waits for the change instead of
    crossing with it.
    """
    db.execute(
        select(Patient.id)
        .where(Patient.user_id == user_id)
        .order_by(Patient.id)
        .with_for_update(read=True, key_share=True)
    )
