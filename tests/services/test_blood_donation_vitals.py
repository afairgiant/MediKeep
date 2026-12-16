"""A blood donation's blood pressure and temperature are kept in a Vitals reading."""

import warnings
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.http.error_handling import ConflictException
from app.core.utils import datetime_utils
from app.crud.blood_donation import blood_donation
from app.crud.patient import patient as patient_crud
from app.crud.vitals import vitals
from app.models.models import BloodDonation, Vitals
from app.schemas.blood_donation import BloodDonationCreate, BloodDonationUpdate
from app.schemas.patient import PatientCreate
from app.schemas.vitals import VitalsCreate, VitalsUpdate
from app.services.blood_donation_vitals import (
    DIASTOLIC_RANGE,
    SYSTOLIC_RANGE,
    TEMPERATURE_RANGE,
)
from tests.utils.user import create_random_user

DONATION_DATE = date(2026, 5, 1)


def _facility(*moment: int) -> datetime:
    """A time on the facility's wall clock, which is what a donation's day is."""
    return datetime(*moment, tzinfo=datetime_utils.get_facility_timezone())


NOON = _facility(2026, 5, 1, 12, 0)


def _create(db: Session, patient_id: int, **overrides) -> BloodDonation:
    data = {
        "donation_date": DONATION_DATE,
        "donation_type": "whole_blood",
        "patient_id": patient_id,
    }
    data.update(overrides)
    return blood_donation.create(db, obj_in=BloodDonationCreate(**data))


def _update(db: Session, donation: BloodDonation, **changes) -> BloodDonation:
    return blood_donation.update(
        db, db_obj=donation, obj_in=BloodDonationUpdate(**changes)
    )


def _reading(db: Session, donation: BloodDonation):
    return (
        db.query(Vitals).filter(Vitals.blood_donation_id == donation.id).one_or_none()
    )


def _by_hand(db: Session, patient_id: int, recorded_date: datetime, **values) -> Vitals:
    reading = Vitals(patient_id=patient_id, recorded_date=recorded_date, **values)
    db.add(reading)
    db.commit()
    return reading


def _other_patient(db: Session):
    owner = create_random_user(db)["user"]
    return patient_crud.create_for_user(
        db,
        user_id=owner.id,
        patient_data=PatientCreate(
            first_name="Other",
            last_name="Donor",
            birth_date=date(1990, 1, 1),
            gender="F",
        ),
    )


def _values(reading: Vitals):
    return reading.systolic_bp, reading.diastolic_bp, reading.temperature


class TestRecordingOnSave:
    def test_create_records_blood_pressure_and_temperature(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=125,
            diastolic_bp=80,
            temperature=98.4,
        )

        reading = _reading(db_session, donation)
        assert _values(reading) == (125, 80, 98.4)
        assert reading.patient_id == test_patient.id
        assert reading.recorded_date == NOON
        # Not an import: the daily import summaries would swallow it
        assert reading.import_source is None
        assert reading.created_at is not None and reading.updated_at is not None

    def test_create_without_either_value_records_nothing(
        self, db_session: Session, test_patient
    ):
        donation = _create(db_session, test_patient.id, hemoglobin=14.2)

        assert _reading(db_session, donation) is None
        assert db_session.query(Vitals).count() == 0

    @pytest.mark.parametrize(
        "given, expected",
        [
            ({"temperature": 98.1}, (None, None, 98.1)),
            ({"systolic_bp": 130}, (130, None, None)),
            ({"diastolic_bp": 70}, (None, 70, None)),
        ],
    )
    def test_any_single_value_is_recorded(
        self, db_session: Session, test_patient, given, expected
    ):
        donation = _create(db_session, test_patient.id, **given)

        assert _values(_reading(db_session, donation)) == expected

    def test_hemoglobin_is_not_carried_over(self, db_session: Session, test_patient):
        donation = _create(
            db_session, test_patient.id, temperature=98.0, hemoglobin=13.9
        )

        assert _values(_reading(db_session, donation)) == (None, None, 98.0)

    def test_saving_again_creates_no_second_reading(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session, test_patient.id, systolic_bp=120, diastolic_bp=75
        )
        first = _reading(db_session, donation)

        _update(db_session, donation, systolic_bp=120, diastolic_bp=75)
        _update(db_session, donation, location="Clinic")

        assert db_session.query(Vitals).count() == 1
        assert _reading(db_session, donation).id == first.id


class TestKeepingInStep:
    def test_changing_date_and_values_updates_the_reading(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=120,
            diastolic_bp=80,
            temperature=98.0,
        )
        reading_id = _reading(db_session, donation).id

        _update(
            db_session,
            donation,
            donation_date=date(2026, 5, 3),
            systolic_bp=130,
            diastolic_bp=85,
            temperature=99.1,
        )

        reading = _reading(db_session, donation)
        assert reading.id == reading_id
        assert _values(reading) == (130, 85, 99.1)
        assert reading.recorded_date == _facility(2026, 5, 3, 12, 0)

    def test_update_sent_without_the_values_leaves_the_reading_alone(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=120,
            diastolic_bp=80,
            temperature=98.0,
        )

        _update(db_session, donation, notes="Felt fine")

        assert _values(_reading(db_session, donation)) == (120, 80, 98.0)

    def test_a_value_saved_by_another_request_is_not_overwritten(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session, test_patient.id, systolic_bp=120, diastolic_bp=80
        )
        # Another request saves 130/85 after this one loaded the donation, which
        # still holds 120/80
        db_session.execute(
            update(BloodDonation)
            .where(BloodDonation.id == donation.id)
            .values(systolic_bp=130, diastolic_bp=85)
            .execution_options(synchronize_session=False)
        )
        assert (donation.systolic_bp, donation.diastolic_bp) == (120, 80)

        _update(db_session, donation, temperature=98.6)

        assert _values(_reading(db_session, donation)) == (130, 85, 98.6)

    def test_value_added_later_is_recorded(self, db_session: Session, test_patient):
        donation = _create(db_session, test_patient.id, temperature=98.0)

        _update(db_session, donation, systolic_bp=118, diastolic_bp=76)

        assert _values(_reading(db_session, donation)) == (118, 76, 98.0)

    def test_reading_is_created_when_the_first_value_is_added(
        self, db_session: Session, test_patient
    ):
        donation = _create(db_session, test_patient.id)
        assert _reading(db_session, donation) is None

        _update(db_session, donation, temperature=97.9)

        assert _values(_reading(db_session, donation)) == (None, None, 97.9)

    def test_value_removed_from_the_donation_is_removed_from_the_reading(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=120,
            diastolic_bp=80,
            temperature=98.0,
        )

        # An update sends null to clear a value
        blood_donation.update(
            db_session,
            db_obj=donation,
            obj_in={"temperature": None},
        )

        assert _values(_reading(db_session, donation)) == (120, 80, None)

    def test_removing_every_value_removes_the_reading(
        self, db_session: Session, test_patient
    ):
        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=120,
            diastolic_bp=80,
            temperature=98.0,
        )

        blood_donation.update(
            db_session,
            db_obj=donation,
            obj_in={"systolic_bp": None, "diastolic_bp": None, "temperature": None},
        )

        assert _reading(db_session, donation) is None
        assert db_session.query(Vitals).count() == 0

    def test_deleting_the_donation_removes_the_reading(
        self, db_session: Session, test_patient
    ):
        donation = _create(db_session, test_patient.id, temperature=98.0)
        assert db_session.query(Vitals).count() == 1

        blood_donation.delete(db_session, id=donation.id)

        assert db_session.query(Vitals).count() == 0

    def test_deleting_the_donation_keeps_readings_entered_by_hand(
        self, db_session: Session, test_patient
    ):
        by_hand = _by_hand(db_session, test_patient.id, NOON, heart_rate=60)
        donation = _create(db_session, test_patient.id, temperature=98.0)

        blood_donation.delete(db_session, id=donation.id)

        assert [v.id for v in db_session.query(Vitals).all()] == [by_hand.id]

    def test_deleting_the_patient_removes_donations_and_their_readings(
        self, db_session: Session, test_patient
    ):
        _create(db_session, test_patient.id, systolic_bp=120, diastolic_bp=80)
        _by_hand(db_session, test_patient.id, NOON, heart_rate=60)

        with warnings.catch_warnings():
            # The reading must go before its donation, not be cascaded away under
            # the ORM's feet (it would warn of a delete that matched fewer rows)
            warnings.filterwarnings("error", message="DELETE statement on table")
            db_session.delete(test_patient)
            db_session.commit()

        assert db_session.query(BloodDonation).count() == 0
        assert db_session.query(Vitals).count() == 0


class TestFacilityZone:
    """The donation's day is the facility's day, in zones far from UTC."""

    @pytest.mark.parametrize("zone", ["Pacific/Auckland", "Pacific/Pago_Pago"])
    def test_reading_is_dated_on_the_donation_day(
        self, db_session: Session, test_patient, monkeypatch, zone
    ):
        monkeypatch.setattr(datetime_utils, "FACILITY_TIMEZONE", ZoneInfo(zone))
        donation = _create(db_session, test_patient.id, temperature=98.0)

        reading = _reading(db_session, donation)

        assert datetime_utils.facility_date(reading.recorded_date) == DONATION_DATE

    def test_hand_entered_reading_late_that_day_is_matched(
        self, db_session: Session, test_patient, monkeypatch
    ):
        monkeypatch.setattr(
            datetime_utils, "FACILITY_TIMEZONE", ZoneInfo("America/Chicago")
        )
        # 22:00 on the donation day is already the next day in UTC
        late = datetime(2026, 5, 1, 22, 0, tzinfo=ZoneInfo("America/Chicago"))
        _by_hand(db_session, test_patient.id, late, temperature=98.0)

        donation = _create(db_session, test_patient.id, temperature=98.0)

        assert _reading(db_session, donation) is None


class TestReadingsEnteredByHand:
    def test_blood_pressure_already_recorded_that_day_is_left_out(
        self, db_session: Session, test_patient
    ):
        by_hand = _by_hand(
            db_session,
            test_patient.id,
            datetime(2026, 5, 1, 8, 30),
            systolic_bp=125,
            diastolic_bp=80,
        )

        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=125,
            diastolic_bp=80,
            temperature=98.4,
        )

        assert _values(_reading(db_session, donation)) == (None, None, 98.4)
        db_session.refresh(by_hand)
        assert _values(by_hand) == (125, 80, None)
        assert by_hand.blood_donation_id is None

    def test_temperature_already_recorded_that_day_is_left_out(
        self, db_session: Session, test_patient
    ):
        _by_hand(db_session, test_patient.id, NOON, temperature=98.4)

        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=125,
            diastolic_bp=80,
            temperature=98.4,
        )

        assert _values(_reading(db_session, donation)) == (125, 80, None)

    def test_nothing_is_created_when_everything_is_already_recorded(
        self, db_session: Session, test_patient
    ):
        _by_hand(
            db_session,
            test_patient.id,
            NOON,
            systolic_bp=125,
            diastolic_bp=80,
            temperature=98.4,
        )

        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=125,
            diastolic_bp=80,
            temperature=98.4,
        )

        assert _reading(db_session, donation) is None
        assert db_session.query(Vitals).count() == 1

    def test_a_reading_with_other_values_is_left_alone(
        self, db_session: Session, test_patient
    ):
        by_hand = _by_hand(
            db_session, test_patient.id, NOON, systolic_bp=118, diastolic_bp=76
        )

        donation = _create(
            db_session, test_patient.id, systolic_bp=125, diastolic_bp=80
        )

        assert _values(_reading(db_session, donation)) == (125, 80, None)
        db_session.refresh(by_hand)
        assert _values(by_hand) == (118, 76, None)

    def test_blood_pressure_is_matched_as_one_measurement(
        self, db_session: Session, test_patient
    ):
        # Same systolic, other diastolic: not the same blood pressure
        _by_hand(db_session, test_patient.id, NOON, systolic_bp=125, diastolic_bp=70)

        donation = _create(
            db_session, test_patient.id, systolic_bp=125, diastolic_bp=80
        )

        assert _values(_reading(db_session, donation)) == (125, 80, None)

    def test_an_empty_value_matches_only_an_empty_one(
        self, db_session: Session, test_patient
    ):
        _by_hand(db_session, test_patient.id, NOON, systolic_bp=125, diastolic_bp=80)

        # Systolic only does not match a full pressure
        partial = _create(db_session, test_patient.id, systolic_bp=125)
        assert _values(_reading(db_session, partial)) == (125, None, None)

        _by_hand(db_session, test_patient.id, NOON, systolic_bp=140)
        # ... but it matches a reading with the same systolic and no diastolic
        matching = _create(db_session, test_patient.id, systolic_bp=140)
        assert _reading(db_session, matching) is None

    def test_matching_uses_the_facility_date_of_the_reading(
        self, db_session: Session, test_patient
    ):
        _by_hand(
            db_session, test_patient.id, _facility(2026, 5, 1, 23, 59), temperature=98.0
        )
        _by_hand(
            db_session, test_patient.id, _facility(2026, 5, 2, 0, 0), temperature=97.0
        )
        _by_hand(
            db_session,
            test_patient.id,
            _facility(2026, 4, 30, 23, 59),
            temperature=96.0,
        )

        same_day = _create(db_session, test_patient.id, temperature=98.0)
        next_day_value = _create(db_session, test_patient.id, temperature=97.0)
        previous_day_value = _create(db_session, test_patient.id, temperature=96.0)

        assert _reading(db_session, same_day) is None
        assert _values(_reading(db_session, next_day_value)) == (None, None, 97.0)
        assert _values(_reading(db_session, previous_day_value)) == (None, None, 96.0)

    def test_another_patients_reading_does_not_match(
        self, db_session: Session, test_patient
    ):
        _by_hand(db_session, _other_patient(db_session).id, NOON, temperature=98.4)

        donation = _create(db_session, test_patient.id, temperature=98.4)

        assert _values(_reading(db_session, donation)) == (None, None, 98.4)

    def test_another_donations_reading_does_not_match(
        self, db_session: Session, test_patient
    ):
        first = _create(db_session, test_patient.id, temperature=98.4)
        second = _create(db_session, test_patient.id, temperature=98.4)

        assert _values(_reading(db_session, first)) == (None, None, 98.4)
        assert _values(_reading(db_session, second)) == (None, None, 98.4)

    def test_a_measurement_already_in_the_reading_is_kept_in_step_unchecked(
        self, db_session: Session, test_patient
    ):
        donation = _create(db_session, test_patient.id, temperature=98.4)
        _by_hand(
            db_session, test_patient.id, datetime(2026, 5, 3, 9, 0), temperature=99.0
        )

        # The donation moves to the day of the hand-entered reading, which has
        # the donation's new temperature
        _update(db_session, donation, donation_date=date(2026, 5, 3), temperature=99.0)

        assert _values(_reading(db_session, donation)) == (None, None, 99.0)

    def test_a_left_out_value_is_added_once_it_differs(
        self, db_session: Session, test_patient
    ):
        by_hand = _by_hand(db_session, test_patient.id, NOON, temperature=98.4)
        donation = _create(db_session, test_patient.id, temperature=98.4)
        assert _reading(db_session, donation) is None

        _update(db_session, donation, temperature=99.2)

        assert _values(_reading(db_session, donation)) == (None, None, 99.2)
        db_session.refresh(by_hand)
        assert by_hand.temperature == 98.4


class TestLimits:
    def _stored(self, db: Session, patient_id: int, **values) -> BloodDonation:
        """A donation as older versions could store it, past the schema's limits."""
        donation = BloodDonation(
            patient_id=patient_id,
            donation_date=DONATION_DATE,
            donation_type="whole_blood",
            **values,
        )
        db.add(donation)
        db.commit()
        return donation

    def test_values_outside_the_vitals_limits_are_left_out(
        self, db_session: Session, test_patient
    ):
        from app.services.blood_donation_vitals import sync_donation_reading

        donation = self._stored(
            db_session,
            test_patient.id,
            systolic_bp=300,
            diastolic_bp=80,
            temperature=70.0,
        )

        sync_donation_reading(db_session, donation)

        assert _values(_reading(db_session, donation)) == (None, 80, None)

    def test_nothing_is_created_when_every_value_is_outside_the_limits(
        self, db_session: Session, test_patient
    ):
        from app.services.blood_donation_vitals import sync_donation_reading

        donation = self._stored(
            db_session,
            test_patient.id,
            systolic_bp=20,
            diastolic_bp=200,
            temperature=130.0,
        )

        sync_donation_reading(db_session, donation)

        assert _reading(db_session, donation) is None

    def test_limits_are_inclusive(self, db_session: Session, test_patient):
        donation = _create(
            db_session,
            test_patient.id,
            systolic_bp=250,
            diastolic_bp=30,
            temperature=115.0,
        )
        assert _values(_reading(db_session, donation)) == (250, 30, 115.0)

        lowest = _create(
            db_session,
            test_patient.id,
            systolic_bp=60,
            diastolic_bp=59,
            temperature=80.0,
        )
        assert _values(_reading(db_session, lowest)) == (60, 59, 80.0)


class TestLimitsMatchTheSchemas:
    """The service repeats the limits of both schemas; these catch them drifting."""

    @pytest.mark.parametrize(
        "field, limits",
        [
            ("systolic_bp", SYSTOLIC_RANGE),
            ("diastolic_bp", DIASTOLIC_RANGE),
            ("temperature", TEMPERATURE_RANGE),
        ],
    )
    def test_both_schemas_accept_exactly_the_limits(self, field, limits):
        low, high = limits
        base_vitals = {"recorded_date": NOON, "patient_id": 1}
        base_donation = {
            "donation_date": DONATION_DATE,
            "donation_type": "whole_blood",
            "patient_id": 1,
        }
        for value in (low, high):
            VitalsCreate(**base_vitals, **{field: value})
            BloodDonationCreate(**base_donation, **{field: value})
        for value in (low - 1, high + 1):
            with pytest.raises(ValueError):
                VitalsCreate(**base_vitals, **{field: value})
            with pytest.raises(ValueError):
                BloodDonationCreate(**base_donation, **{field: value})


class TestSavedTogether:
    def test_a_failing_reading_leaves_no_donation(
        self, db_session: Session, test_patient, monkeypatch
    ):
        def fail(db, donation):
            raise RuntimeError("reading failed")

        monkeypatch.setattr("app.crud.blood_donation.sync_donation_reading", fail)

        with pytest.raises(RuntimeError):
            _create(db_session, test_patient.id, temperature=98.0)

        assert db_session.query(BloodDonation).count() == 0

    def test_a_failing_reading_leaves_the_donation_unchanged(
        self, db_session: Session, test_patient, monkeypatch
    ):
        donation = _create(db_session, test_patient.id, temperature=98.0)

        def fail(db, donation):
            raise RuntimeError("reading failed")

        monkeypatch.setattr("app.crud.blood_donation.sync_donation_reading", fail)

        with pytest.raises(RuntimeError):
            _update(db_session, donation, temperature=99.0)

        db_session.expire_all()
        assert db_session.get(BloodDonation, donation.id).temperature == 98.0


class TestLinkedReadingIsProtected:
    def test_a_linked_reading_cannot_be_updated(
        self, db_session: Session, test_patient
    ):
        donation = _create(db_session, test_patient.id, temperature=98.0)
        reading = _reading(db_session, donation)

        with pytest.raises(ConflictException):
            vitals.update(
                db_session, db_obj=reading, obj_in=VitalsUpdate(temperature=99.0)
            )

        db_session.refresh(reading)
        assert reading.temperature == 98.0

    def test_a_linked_reading_cannot_be_deleted(
        self, db_session: Session, test_patient
    ):
        donation = _create(db_session, test_patient.id, temperature=98.0)
        reading = _reading(db_session, donation)

        with pytest.raises(ConflictException):
            vitals.delete(db_session, id=reading.id)

        assert _reading(db_session, donation) is not None

    def test_a_reading_entered_by_hand_can_still_be_changed_and_deleted(
        self, db_session: Session, test_patient
    ):
        by_hand = _by_hand(db_session, test_patient.id, NOON, heart_rate=60)

        vitals.update(db_session, db_obj=by_hand, obj_in=VitalsUpdate(heart_rate=62))
        assert by_hand.heart_rate == 62

        vitals.delete(db_session, id=by_hand.id)
        assert db_session.query(Vitals).count() == 0
