from typing import Any, Dict, List, Optional, Union

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.crud.base import CRUDBase
from app.models.models import EmergencyContact
from app.schemas.emergency_contact import EmergencyContactCreate, EmergencyContactUpdate


class CRUDEmergencyContact(
    CRUDBase[EmergencyContact, EmergencyContactCreate, EmergencyContactUpdate]
):
    """
    Emergency Contact CRUD operations.

    Manages emergency contacts for patients with proper validation
    and relationship handling.

    A patient has at most one primary contact: marking one as primary clears the
    mark from the others, active or not.
    """

    def _clear_primary(
        self, db: Session, *, patient_id: int, keep_id: Optional[int] = None
    ) -> None:
        """Unmark the patient's primary contact, except keep_id. Not committed:
        the write that follows commits it."""
        query = db.query(EmergencyContact).filter(
            EmergencyContact.patient_id == patient_id,
            EmergencyContact.is_primary.is_(True),
        )
        if keep_id is not None:
            query = query.filter(EmergencyContact.id != keep_id)
        query.update({"is_primary": False})

    def update(
        self,
        db: Session,
        *,
        db_obj: EmergencyContact,
        obj_in: Union[EmergencyContactUpdate, Dict[str, Any]],
    ) -> EmergencyContact:
        data = self._normalize_input(obj_in, exclude_unset=True)
        if data.get("is_primary") is True:
            self._clear_primary(db, patient_id=db_obj.patient_id, keep_id=db_obj.id)
        return super().update(db, db_obj=db_obj, obj_in=obj_in)

    def get_by_patient_id(
        self, db: Session, *, patient_id: int
    ) -> List[EmergencyContact]:
        """
        Get all emergency contacts for a specific patient.

        Args:
            db: Database session
            patient_id: ID of the patient

        Returns:
            List of emergency contacts for the patient
        """
        return self.query(
            db=db,
            filters={"patient_id": patient_id},
            order_by="name",
        )

    def get_primary_contact(
        self, db: Session, *, patient_id: int
    ) -> Optional[EmergencyContact]:
        """
        Get the primary emergency contact for a patient.

        Args:
            db: Database session
            patient_id: ID of the patient

        Returns:
            Primary emergency contact if exists, None otherwise
        """
        contacts = self.query(
            db=db,
            filters={"patient_id": patient_id, "is_primary": True, "is_active": True},
            limit=1,
        )
        return contacts[0] if contacts else None

    def set_primary_contact(
        self, db: Session, *, contact_id: int, patient_id: int
    ) -> EmergencyContact:
        """
        Set a contact as the primary emergency contact.
        This will unset any existing primary contact for the patient.

        Args:
            db: Database session
            contact_id: ID of the contact to set as primary
            patient_id: ID of the patient

        Returns:
            Updated emergency contact
        """
        contact = self.get(db, id=contact_id)
        if contact and contact.patient_id == patient_id:
            return self.update(db, db_obj=contact, obj_in={"is_primary": True})

        raise ValueError("Contact not found or doesn't belong to this patient")

    def create_for_patient(
        self, db: Session, *, patient_id: int, obj_in: EmergencyContactCreate
    ) -> EmergencyContact:
        """
        Create an emergency contact for a patient.

        Args:
            db: Database session
            patient_id: ID of the patient
            obj_in: Emergency contact creation data

        Returns:
            Created emergency contact
        """
        # Set the patient_id
        create_data = obj_in.model_dump()
        create_data["patient_id"] = patient_id

        if create_data.get("is_primary", False):
            self._clear_primary(db, patient_id=patient_id)

        # Create the new contact
        db_obj = EmergencyContact(**create_data)
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def get_active_contacts(
        self, db: Session, *, patient_id: int
    ) -> List[EmergencyContact]:
        """
        Get all active emergency contacts for a patient.

        Returns contacts ordered by primary status (primary first),
        then alphabetically by name.

        Args:
            db: Database session
            patient_id: ID of the patient

        Returns:
            List of active emergency contacts ordered by is_primary DESC, name ASC
        """
        return (
            db.query(self.model)
            .filter(self.model.patient_id == patient_id, self.model.is_active.is_(True))
            .order_by(desc(self.model.is_primary), self.model.name)
            .all()
        )


emergency_contact = CRUDEmergencyContact(EmergencyContact)
