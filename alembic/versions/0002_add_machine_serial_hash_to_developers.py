"""Add machine serial hash to developers."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_add_machine_serial_hash_to_developers"
down_revision = "0001_initial_store_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = "scrape_data" if bind.dialect.name == "postgresql" else None
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("developers", schema=schema)}
    if "machine_serial_hash" in columns:
        return

    if bind.dialect.name == "postgresql":
        op.add_column(
            "developers",
            sa.Column("machine_serial_hash", sa.Text(), nullable=True),
            schema=schema,
        )
        return

    op.add_column(
        "developers",
        sa.Column("machine_serial_hash", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    schema = "scrape_data" if bind.dialect.name == "postgresql" else None
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("developers", schema=schema)}
    if "machine_serial_hash" not in columns:
        return

    if bind.dialect.name == "postgresql":
        op.drop_column("developers", "machine_serial_hash", schema=schema)
        return

    op.drop_column("developers", "machine_serial_hash")
