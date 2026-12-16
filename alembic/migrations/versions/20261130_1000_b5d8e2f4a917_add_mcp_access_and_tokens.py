"""Add MCP access settings and tokens

Revision ID: b5d8e2f4a917
Revises: 7daea8664b24
Create Date: 2026-11-30 10:00:00.000000

Adds each user's MCP settings, their MCP tokens and the patients each token may
reach, and the columns that attribute an activity entry to an agent's token.
"""

import sqlalchemy as sa
from alembic import op

revision = "b5d8e2f4a917"
down_revision = "7daea8664b24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mcp_user_access",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "allowed_changed_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("allowed_changed_at", sa.DateTime(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("notice", sa.String(length=32), nullable=True),
        sa.Column("notice_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "mcp_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("token_prefix", sa.String(length=12), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_reason", sa.String(length=32), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_ip", sa.String(length=45), nullable=True),
        sa.Column("last_client_name", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("idx_mcp_tokens_user_id", "mcp_tokens", ["user_id"])

    op.create_table(
        "mcp_token_patients",
        sa.Column(
            "token_id",
            sa.Integer(),
            sa.ForeignKey("mcp_tokens.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "patient_id",
            sa.Integer(),
            sa.ForeignKey("patients.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index(
        "idx_mcp_token_patients_patient_id", "mcp_token_patients", ["patient_id"]
    )

    with op.batch_alter_table("activity_logs") as batch_op:
        batch_op.add_column(
            sa.Column("actor_type", sa.String(length=16), nullable=True)
        )
        batch_op.add_column(sa.Column("mcp_token_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_activity_logs_mcp_token_id",
            "mcp_tokens",
            ["mcp_token_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("idx_activity_actor_type", ["actor_type"])


def downgrade() -> None:
    with op.batch_alter_table("activity_logs") as batch_op:
        batch_op.drop_index("idx_activity_actor_type")
        batch_op.drop_constraint("fk_activity_logs_mcp_token_id", type_="foreignkey")
        batch_op.drop_column("mcp_token_id")
        batch_op.drop_column("actor_type")

    op.drop_index("idx_mcp_token_patients_patient_id", table_name="mcp_token_patients")
    op.drop_table("mcp_token_patients")
    op.drop_index("idx_mcp_tokens_user_id", table_name="mcp_tokens")
    op.drop_table("mcp_tokens")
    op.drop_table("mcp_user_access")
