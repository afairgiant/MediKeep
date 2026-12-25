"""backfill vitals bmi

Revision ID: cb7e3ce9839d
Revises: 7c2e9a4f1b53
Create Date: 2026-12-21 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "cb7e3ce9839d"
down_revision = "7c2e9a4f1b53"
branch_labels = None
depends_on = None

# Kept local so this migration does not change if app code does
BMI_MIN = 10.0
BMI_MAX = 100.0


def _derive_bmi(weight_lbs, height_inches):
    if not weight_lbs or not height_inches or weight_lbs <= 0 or height_inches <= 0:
        return None
    try:
        bmi = round((weight_lbs / (height_inches**2)) * 703, 1)
    except (ZeroDivisionError, OverflowError):
        return None
    return bmi if BMI_MIN <= bmi <= BMI_MAX else None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, weight, height FROM vitals "
            "WHERE weight IS NOT NULL AND height IS NOT NULL"
        )
    ).fetchall()
    updates = [
        {
            "id": row.id,
            "weight": row.weight,
            "height": row.height,
            "bmi": _derive_bmi(row.weight, row.height),
        }
        for row in rows
    ]
    if updates:
        # A reading edited since the SELECT must not get a BMI from its old values
        bind.execute(
            sa.text(
                "UPDATE vitals SET bmi = :bmi "
                "WHERE id = :id AND weight = :weight AND height = :height"
            ),
            updates,
        )


def downgrade() -> None:
    # Earlier code prefers a stored BMI, which its edits would leave stale
    op.get_bind().execute(
        sa.text(
            "UPDATE vitals SET bmi = NULL "
            "WHERE weight IS NOT NULL AND height IS NOT NULL"
        )
    )
