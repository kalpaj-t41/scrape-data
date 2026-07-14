"""Replace machine serial hash with raw machine serial id."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_replace_machine_serial_hash_with_id"
down_revision = "0002_add_machine_serial_hash_to_developers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = "scrape_data" if bind.dialect.name == "postgresql" else None
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("developers", schema=schema)}
    if "machine_serial_id" in columns:
        return
    if "machine_serial_hash" in columns:
        if bind.dialect.name == "postgresql":
            op.execute("ALTER TABLE scrape_data.developers RENAME COLUMN machine_serial_hash TO machine_serial_id")
        else:
            op.execute("ALTER TABLE developers RENAME COLUMN machine_serial_hash TO machine_serial_id")
        return

    if bind.dialect.name == "postgresql":
        op.add_column(
            "developers",
            sa.Column("machine_serial_id", sa.Text(), nullable=True),
            schema=schema,
        )
        return

    op.add_column(
        "developers",
        sa.Column("machine_serial_id", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    schema = "scrape_data" if bind.dialect.name == "postgresql" else None
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("developers", schema=schema)}
    if "machine_serial_hash" in columns:
        return
    if "machine_serial_id" not in columns:
        return

    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE scrape_data.developers RENAME COLUMN machine_serial_id TO machine_serial_hash")
        return

    op.execute("ALTER TABLE developers RENAME COLUMN machine_serial_id TO machine_serial_hash")
