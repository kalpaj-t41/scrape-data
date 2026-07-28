from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "test_branch_ingest.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("test_branch_ingest_script", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_child_env_uses_isolated_state_paths(monkeypatch):
    script = _load_script()
    monkeypatch.delenv("PYTHONPATH", raising=False)

    env = script.build_child_env("postgresql://postgres:postgres@localhost:5432/scrape_data_branch_test")

    state_root = script.REPO_ROOT / ".tmp" / "test-ingest" / ".claude-metrics-prod"
    assert env["SCRAPE_DATA_CURSOR_STATE"] == str(state_root / "push_cursor.json")
    assert env["SCRAPE_DATA_CODEX_CURSOR_STATE"] == str(state_root / "codex_push_cursor.json")
    assert env["SCRAPE_DATA_OUTBOX_DIR"] == str(state_root / "outbox")
    assert env["SCRAPE_DATA_ALLOW_INSECURE_HTTP"] == "1"
    assert str(script.SRC_DIR) in env["PYTHONPATH"].split(os.pathsep)


def test_resolve_db_urls_rejects_protected_database():
    script = _load_script()
    args = type(
        "Args",
        (),
        {
            "postgres_admin_url": "postgresql://postgres:postgres@localhost:5432/postgres",
            "test_db_name": "postgres",
        },
    )()

    try:
        script.resolve_db_urls(args, {})
    except SystemExit as exc:
        assert "protected database" in str(exc)
    else:
        raise AssertionError("expected SystemExit")


def test_assert_clean_worktree_rejects_dirty_status(monkeypatch):
    script = _load_script()

    def fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(_args[0], 0, stdout=" M .gitignore\n", stderr="")

    monkeypatch.setattr(script.subprocess, "run", fake_run)

    try:
        script.assert_clean_worktree(script.REPO_ROOT, force=False)
    except SystemExit as exc:
        assert "uncommitted changes" in str(exc)
    else:
        raise AssertionError("expected SystemExit")


def test_with_database_replaces_url_path():
    script = _load_script()

    assert (
        script.with_database("postgresql://user:pass@localhost:5432/postgres?sslmode=disable", "branch_test")
        == "postgresql://user:pass@localhost:5432/branch_test?sslmode=disable"
    )


def test_resolve_repo_settings_uses_configured_branches():
    script = _load_script()
    args = type(
        "Args",
        (),
        {
            "branch": None,
            "remote": None,
            "ingest_repo_path": None,
            "ingest_branch": None,
            "ingest_remote": None,
        },
    )()

    repos = script.resolve_repo_settings(
        args,
        {
            "TEST_INGEST_SCRAPE_DATA_BRANCH": "migration-testing",
            "TEST_INGEST_INGEST_REPO_PATH": "/tmp/scrape-data-ingest",
            "TEST_INGEST_INGEST_BRANCH": "dev",
        },
    )

    assert repos.scrape_data_branch == "migration-testing"
    assert repos.scrape_data_remote == "origin"
    assert repos.ingest_repo_path == Path("/tmp/scrape-data-ingest")
    assert repos.ingest_branch == "dev"
    assert repos.ingest_remote == "origin"
