"""Initial raw store schema for SQLite and PostgreSQL."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_store_schema"
down_revision = None
branch_labels = None
depends_on = None


def _create_sqlite() -> None:
    op.create_table(
        "session_metas",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("week", sa.Text()),
        sa.Column("date", sa.Text()),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("claude_dir", sa.Text()),
        sa.Column("account_type", sa.Text()),
        sa.Column("project_path", sa.Text()),
        sa.Column("git_org", sa.Text()),
        sa.Column("git_project", sa.Text()),
        sa.Column("team", sa.Text()),
        sa.Column("source", sa.Text()),
        sa.Column("start_time", sa.Text()),
        sa.Column("start_dt", sa.Text()),
        sa.Column("duration_minutes", sa.Float()),
        sa.Column("user_message_count", sa.Integer(), server_default="0"),
        sa.Column("assistant_message_count", sa.Integer(), server_default="0"),
        sa.Column("input_tokens", sa.Integer(), server_default="0"),
        sa.Column("output_tokens", sa.Integer(), server_default="0"),
        sa.Column("lines_added", sa.Integer(), server_default="0"),
        sa.Column("lines_removed", sa.Integer(), server_default="0"),
        sa.Column("files_modified", sa.Integer(), server_default="0"),
        sa.Column("git_commits", sa.Integer(), server_default="0"),
        sa.Column("git_pushes", sa.Integer(), server_default="0"),
        sa.Column("tool_errors", sa.Integer(), server_default="0"),
        sa.Column("user_interruptions", sa.Integer(), server_default="0"),
        sa.Column("uses_task_agent", sa.Integer(), server_default="0"),
        sa.Column("uses_mcp", sa.Integer(), server_default="0"),
        sa.Column("uses_web_search", sa.Integer(), server_default="0"),
        sa.Column("uses_web_fetch", sa.Integer(), server_default="0"),
        sa.Column("first_prompt", sa.Text()),
        sa.Column("last_prompt_ts", sa.Text()),
        sa.Column("ai_title", sa.Text()),
        sa.Column("tool_counts", sa.Text(), server_default="{}"),
        sa.Column("languages", sa.Text(), server_default="{}"),
        sa.Column("user_response_times", sa.Text(), server_default="[]"),
        sa.Column("agent_names", sa.Text(), server_default="[]"),
    )
    op.create_index("idx_sm_dev", "session_metas", ["developer_key"])
    op.create_index("idx_sm_week", "session_metas", ["week"])
    op.create_index("idx_sm_date", "session_metas", ["date"])

    op.create_table(
        "turn_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text()),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), server_default="turn"),
        sa.Column("user_ts", sa.Text()),
        sa.Column("assistant_ts", sa.Text()),
        sa.Column("agent_ms", sa.Float()),
        sa.Column("is_sidechain", sa.Integer(), server_default="0"),
        sa.Column("permission_mode", sa.Text()),
        sa.Column("tool_uses", sa.Text(), server_default="[]"),
        sa.Column("agent_colors_in_session", sa.Integer(), server_default="0"),
        sa.Column("command", sa.Text()),
        sa.Column("prompt_text", sa.Text()),
    )
    op.create_index("idx_te_sid", "turn_events", ["session_id"])
    op.create_index("idx_te_dev", "turn_events", ["developer_key"])

    op.create_table(
        "facets",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("developer_key", sa.Text()),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )

    op.create_table(
        "agent_tasks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text()),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("task_id", sa.Text()),
        sa.Column("agent_name", sa.Text()),
        sa.Column("task_description", sa.Text()),
        sa.Column("status", sa.Text()),
        sa.Column("enqueued_at", sa.Text()),
        sa.Column("week", sa.Text()),
    )
    op.create_index("idx_at_sid", "agent_tasks", ["session_id"])
    op.create_index("idx_at_dev", "agent_tasks", ["developer_key"])
    op.create_index("idx_at_week", "agent_tasks", ["week"])
    op.create_index("idx_at_name", "agent_tasks", ["agent_name"])

    op.create_table(
        "background_tasks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text()),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("enqueued_at", sa.Text()),
        sa.Column("week", sa.Text()),
    )
    op.create_index("idx_bt_sid", "background_tasks", ["session_id"])

    op.create_table(
        "app_state",
        sa.Column("developer_key", sa.Text(), primary_key=True),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )

    op.create_table(
        "plans",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("pushed_at", sa.Text(), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
    )

    op.create_table(
        "developers",
        sa.Column("developer_key", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text()),
        sa.Column("email", sa.Text()),
        sa.Column("claude_dirs", sa.Text()),
        sa.Column("pushed_at", sa.Text(), nullable=False),
    )

    op.create_table(
        "busy_segments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("start_ts", sa.Text()),
        sa.Column("end_ts", sa.Text()),
        sa.Column("is_sidechain", sa.Integer(), server_default="0"),
        sa.Column("week", sa.Text()),
    )
    op.create_index("idx_bs_sid", "busy_segments", ["session_id"])
    op.create_index("idx_bs_dev", "busy_segments", ["developer_key"])
    op.create_index("idx_bs_week", "busy_segments", ["week"])


def _create_postgres() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS scrape_data")

    op.create_table(
        "session_metas",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("claude_dir", sa.Text()),
        sa.Column("account_type", sa.Text()),
        sa.Column("project_path", sa.Text()),
        sa.Column("start_time", sa.DateTime(timezone=True)),
        sa.Column("week", sa.Text()),
        sa.Column("date", sa.Date()),
        sa.Column("duration_minutes", sa.Integer()),
        sa.Column("user_message_count", sa.Integer()),
        sa.Column("assistant_message_count", sa.Integer()),
        sa.Column("lines_added", sa.Integer(), server_default="0"),
        sa.Column("lines_removed", sa.Integer(), server_default="0"),
        sa.Column("files_modified", sa.Integer(), server_default="0"),
        sa.Column("git_commits", sa.Integer(), server_default="0"),
        sa.Column("git_pushes", sa.Integer(), server_default="0"),
        sa.Column("first_prompt", sa.Text()),
        sa.Column("user_interruptions", sa.Integer(), server_default="0"),
        sa.Column("tool_errors", sa.Integer(), server_default="0"),
        sa.Column("uses_task_agent", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("uses_mcp", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("uses_web_search", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("uses_web_fetch", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("input_tokens", sa.Integer(), server_default="0"),
        sa.Column("output_tokens", sa.Integer(), server_default="0"),
        sa.Column("tool_counts", sa.JSON(), server_default=sa.text("'{}'::jsonb")),
        sa.Column("languages", sa.JSON(), server_default=sa.text("'{}'::jsonb")),
        sa.Column("user_response_times", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("last_prompt_ts", sa.DateTime(timezone=True)),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("ai_title", sa.Text()),
        sa.Column("agent_names", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("source", sa.Text()),
        schema="scrape_data",
    )
    op.create_index("idx_sm_dev", "session_metas", ["developer_key"], schema="scrape_data")
    op.create_index("idx_sm_week", "session_metas", ["week"], schema="scrape_data")
    op.create_index("idx_sm_date", "session_metas", ["date"], schema="scrape_data")

    op.create_table(
        "turn_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False, server_default="turn"),
        sa.Column("user_ts", sa.DateTime(timezone=True)),
        sa.Column("assistant_ts", sa.DateTime(timezone=True)),
        sa.Column("agent_ms", sa.Numeric(12, 1)),
        sa.Column("is_sidechain", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("permission_mode", sa.Text()),
        sa.Column("tool_uses", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("agent_colors_in_session", sa.Integer(), server_default="0"),
        sa.Column("command", sa.Text()),
        sa.Column("prompt_text", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )
    op.create_index("idx_te_sid", "turn_events", ["session_id"], schema="scrape_data")
    op.create_index("idx_te_dev", "turn_events", ["developer_key"], schema="scrape_data")
    op.create_index("idx_te_etype", "turn_events", ["event_type"], schema="scrape_data")

    op.create_table(
        "facets",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("developer_key", sa.Text()),
        sa.Column("underlying_goal", sa.Text()),
        sa.Column("goal_categories", sa.JSON(), server_default=sa.text("'{}'::jsonb")),
        sa.Column("outcome", sa.Text()),
        sa.Column("session_type", sa.Text()),
        sa.Column("claude_helpfulness", sa.Text()),
        sa.Column("friction_counts", sa.JSON(), server_default=sa.text("'{}'::jsonb")),
        sa.Column("friction_detail", sa.Text()),
        sa.Column("primary_success", sa.Text()),
        sa.Column("brief_summary", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )

    op.create_table(
        "app_state",
        sa.Column("developer_key", sa.Text(), primary_key=True),
        sa.Column("total_startups", sa.Integer(), server_default="0"),
        sa.Column("has_used_background_task", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("install_methods", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("accounts", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )

    op.create_table(
        "plans",
        sa.Column("developer_key", sa.Text(), primary_key=True),
        sa.Column("total_plans", sa.Integer(), server_default="0"),
        sa.Column("new_plans_since_last_run", sa.Integer(), server_default="0"),
        sa.Column("plan_names", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )

    op.create_table(
        "agent_tasks",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("task_id", sa.Text()),
        sa.Column("agent_name", sa.Text()),
        sa.Column("task_description", sa.Text()),
        sa.Column("status", sa.Text()),
        sa.Column("enqueued_at", sa.DateTime(timezone=True)),
        sa.Column("week", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )
    op.create_index("idx_at_sid", "agent_tasks", ["session_id"], schema="scrape_data")
    op.create_index("idx_at_dev", "agent_tasks", ["developer_key"], schema="scrape_data")
    op.create_index("idx_at_week", "agent_tasks", ["week"], schema="scrape_data")
    op.create_index("idx_at_name", "agent_tasks", ["agent_name"], schema="scrape_data")

    op.create_table(
        "background_tasks",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("enqueued_at", sa.DateTime(timezone=True)),
        sa.Column("week", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )
    op.create_index("idx_bt_sid", "background_tasks", ["session_id"], schema="scrape_data")

    op.create_table(
        "developers",
        sa.Column("developer_key", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text()),
        sa.Column("email", sa.Text()),
        sa.Column("claude_dirs", sa.JSON(), server_default=sa.text("'[]'::jsonb")),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )

    op.create_table(
        "busy_segments",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("developer_key", sa.Text(), nullable=False),
        sa.Column("start_ts", sa.DateTime(timezone=True)),
        sa.Column("end_ts", sa.DateTime(timezone=True)),
        sa.Column("is_sidechain", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("week", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        schema="scrape_data",
    )
    op.create_index("idx_bs_sid", "busy_segments", ["session_id"], schema="scrape_data")
    op.create_index("idx_bs_dev", "busy_segments", ["developer_key"], schema="scrape_data")
    op.create_index("idx_bs_week", "busy_segments", ["week"], schema="scrape_data")


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        _create_postgres()
    else:
        _create_sqlite()


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        for name in (
            "busy_segments",
            "developers",
            "background_tasks",
            "agent_tasks",
            "plans",
            "app_state",
            "facets",
            "turn_events",
            "session_metas",
        ):
            op.drop_table(name, schema="scrape_data")
        op.execute("DROP SCHEMA IF EXISTS scrape_data")
        return

    for name in (
        "busy_segments",
        "developers",
        "plans",
        "app_state",
        "background_tasks",
        "agent_tasks",
        "facets",
        "turn_events",
        "session_metas",
    ):
        op.drop_table(name)
