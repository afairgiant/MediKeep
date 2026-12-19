"""Store every date-time column in UTC

Revision ID: b8d4f1a6c3e9
Revises: e3a7c5b21d84
Create Date: 2026-12-14 12:00:00.000000

The app now runs its PostgreSQL sessions in UTC (#1394). Before, a session used
the database server's zone, so aware values, server defaults and now() were
stored as the server's local time. This converts those rows.

Columns the app wrote as naive UTC are left alone, as are columns written both
ways. Readings imported from a device file hold the device's local time, and a
blood donation's reading was written at noon UTC and is now noon in the facility
zone, so these are converted from the facility zone (TZ) instead.

Converting assumes the server's zone, and TZ, are what they were when the rows
were written. Times in the hour repeated when clocks go back cannot be told
apart and are read as standard time.

PostgreSQL only: SQLite stored aware values as UTC already.
"""

import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from alembic import context, op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "b8d4f1a6c3e9"
down_revision = "e3a7c5b21d84"
branch_labels = None
depends_on = None

# Zones that are UTC all year. One that is UTC only part of the year, such as
# Europe/London, is not here: its summer rows need converting.
UTC_ZONES = {
    "utc",
    "etc/utc",
    "uct",
    "etc/uct",
    "universal",
    "etc/universal",
    "zulu",
    "etc/zulu",
    "gmt",
    "etc/gmt",
    "greenwich",
    "etc/greenwich",
}

# Columns written with an aware value or by the database's now(), per table
SERVER_ZONE_COLUMNS = {
    "allergies": ("created_at", "updated_at"),
    "backup_records": ("created_at",),
    "blood_donations": ("created_at", "updated_at"),
    "condition_medications": ("created_at", "updated_at"),
    "conditions": ("created_at", "updated_at"),
    "emergency_contacts": ("created_at", "updated_at"),
    "encounter_conditions": ("created_at", "updated_at"),
    "encounter_imaging_studies": ("created_at", "updated_at"),
    "encounter_injuries": ("created_at", "updated_at"),
    "encounter_lab_results": ("created_at", "updated_at"),
    "encounter_medications": ("created_at", "updated_at"),
    "encounter_procedures": ("created_at", "updated_at"),
    "encounter_symptoms": ("created_at", "updated_at"),
    "encounters": ("created_at", "updated_at"),
    "entity_files": ("created_at",),
    "family_conditions": ("created_at", "updated_at"),
    "family_history_shares": ("created_at", "expires_at", "updated_at"),
    "family_members": ("created_at", "updated_at"),
    "imaging_instances": ("created_at", "updated_at"),
    "imaging_series": ("created_at", "updated_at"),
    "imaging_studies": ("created_at", "updated_at"),
    "imaging_study_conditions": ("created_at", "updated_at"),
    "imaging_study_procedures": ("created_at", "updated_at"),
    "immunizations": ("created_at", "updated_at"),
    "import_provenance": ("imported_at",),
    "injuries": ("created_at", "updated_at"),
    "injury_conditions": ("created_at", "updated_at"),
    "injury_medications": ("created_at", "updated_at"),
    "injury_procedures": ("created_at", "updated_at"),
    "injury_treatments": ("created_at", "updated_at"),
    "injury_types": ("created_at", "updated_at"),
    "insurances": ("created_at", "updated_at"),
    "invitations": ("created_at", "expires_at", "responded_at", "updated_at"),
    "lab_result_conditions": ("created_at", "updated_at"),
    "lab_result_medications": ("created_at", "updated_at"),
    "lab_result_procedures": ("created_at", "updated_at"),
    "lab_results": ("created_at", "updated_at"),
    "lab_test_components": ("created_at", "updated_at"),
    "mcp_tokens": ("updated_at",),
    "mcp_user_access": ("created_at", "updated_at"),
    "medical_equipment": ("created_at", "updated_at"),
    "medical_specialties": ("created_at", "updated_at"),
    "medications": ("created_at", "updated_at"),
    "notification_channels": (
        "created_at",
        "last_test_at",
        "last_used_at",
        "updated_at",
    ),
    "notification_history": ("created_at", "sent_at"),
    "notification_preferences": ("created_at", "updated_at"),
    "patient_photos": ("updated_at", "uploaded_at"),
    "patient_shares": ("created_at", "expires_at", "updated_at"),
    "patients": ("created_at", "updated_at"),
    "pharmacies": ("created_at", "updated_at"),
    "practices": ("created_at", "updated_at"),
    "practitioners": ("created_at", "updated_at"),
    "procedures": ("created_at", "updated_at"),
    "report_generation_audit": ("created_at",),
    "report_templates": ("created_at",),
    "standardized_tests": ("created_at", "updated_at"),
    "standardized_vaccines": ("created_at", "updated_at"),
    "symptom_conditions": ("created_at", "updated_at"),
    "symptom_entries": ("created_at", "updated_at"),
    "symptom_medications": ("created_at", "updated_at"),
    "symptom_occurrences": ("created_at", "updated_at"),
    "symptom_treatments": ("created_at", "updated_at"),
    "symptoms": ("created_at", "updated_at"),
    "system_settings": ("created_at", "updated_at"),
    "treatment_encounters": ("created_at", "updated_at"),
    "treatment_equipment": ("created_at", "updated_at"),
    "treatment_lab_results": ("created_at", "updated_at"),
    "treatment_medications": ("created_at", "updated_at"),
    "treatments": ("created_at", "updated_at"),
    "trusted_devices": ("created_at", "expires_at", "last_used_at", "updated_at"),
    "user_backup_codes": ("created_at", "updated_at", "used_at"),
    "user_preferences": ("created_at", "updated_at"),
    "user_tags": ("created_at",),
    "user_totp": ("created_at", "enabled_at", "updated_at"),
    "users": ("created_at", "last_login_at", "updated_at"),
}


def _table(name, *names):
    # A bare table: the ORM's onupdate would rewrite updated_at
    return sa.table(name, *(sa.column(column) for column in names))


def _move(table, columns, from_zone, to_zone, *where):
    """Rewrite wall times in ``from_zone`` as wall times in ``to_zone``."""
    values = {
        # timezone() is AT TIME ZONE: wall time to instant, then back to wall time
        column: sa.func.timezone(to_zone, sa.func.timezone(from_zone, table.c[column]))
        for column in columns
    }
    op.execute(table.update().where(*where).values(values))


def _move_server_zone_rows(from_zone, to_zone):
    for name, columns in SERVER_ZONE_COLUMNS.items():
        _move(_table(name, *columns), columns, from_zone, to_zone)

    # A blood donation's reading is written as naive noon UTC, and so are the
    # created_at and updated_at of one an earlier migration added (equal there)
    vitals = _table(
        "vitals",
        "created_at",
        "updated_at",
        "recorded_date",
        "blood_donation_id",
        "import_source",
    )
    _move(
        vitals,
        ["created_at", "updated_at"],
        from_zone,
        to_zone,
        sa.or_(
            vitals.c.blood_donation_id.is_(None),
            vitals.c.created_at != vitals.c.updated_at,
        ),
    )
    _move(
        vitals,
        ["recorded_date"],
        from_zone,
        to_zone,
        vitals.c.blood_donation_id.is_(None),
        vitals.c.import_source.is_(None),
    )

    # Files copied from lab_result_files kept that table's naive UTC upload time
    files = _table("entity_files", "entity_type", "file_path", "uploaded_at")
    old_files = _table("lab_result_files", "file_path", "uploaded_at")
    copied = sa.exists().where(
        files.c.entity_type == "lab-result",
        old_files.c.file_path == files.c.file_path,
        old_files.c.uploaded_at == files.c.uploaded_at,
    )
    _move(files, ["uploaded_at"], from_zone, to_zone, ~copied)


def _move_facility_zone_readings(from_zone, to_zone):
    vitals = _table("vitals", "recorded_date", "import_source", "blood_donation_id")
    _move(
        vitals,
        ["recorded_date"],
        from_zone,
        to_zone,
        sa.or_(
            vitals.c.import_source.is_not(None),
            vitals.c.blood_donation_id.is_not(None),
        ),
    )


def _facility_zone():
    """TZ as the app read it when this was written; UTC if unset or unknown."""
    name = os.getenv("TZ", "UTC")
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return "UTC"
    return name


def _zones():
    """The server's zone (recorded by env.py) and the facility's, unless UTC."""
    server = context.config.attributes["server_timezone"]
    facility = _facility_zone()
    return [None if z.lower() in UTC_ZONES else z for z in (server, facility)]


def _set_session_zone(zone):
    op.execute(sa.select(sa.func.set_config("TimeZone", zone, False)))


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    server, facility = _zones()
    if server:
        _move_server_zone_rows(server, "UTC")
    if facility:
        _move_facility_zone_readings(facility, "UTC")
    # Migrations after this one in the same run write UTC, as the app does
    _set_session_zone("UTC")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    server, facility = _zones()
    if server:
        _move_server_zone_rows("UTC", server)
    if facility:
        _move_facility_zone_readings("UTC", facility)
    # Earlier revisions expect the server's zone
    _set_session_zone(context.config.attributes["server_timezone"])
