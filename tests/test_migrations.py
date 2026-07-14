import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scrape_data.migrate import upgrade_database  # noqa: E402


def _sqlite_columns(db_path: Path, table: str) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    finally:
        conn.close()
    return {row[1] for row in rows}


def _sqlite_version(db_path: Path) -> str | None:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def test_upgrade_database_fresh_sqlite_reaches_head(tmp_path: Path):
    db_path = tmp_path / "fresh.db"

    upgrade_database(f"sqlite:///{db_path}")

    assert _sqlite_version(db_path) == "0003_replace_machine_serial_hash_with_id"
    columns = _sqlite_columns(db_path, "developers")
    assert "machine_serial_id" in columns
    assert "machine_serial_hash" not in columns


def test_upgrade_database_tolerates_existing_machine_serial_hash_at_0001(tmp_path: Path):
    db_path = tmp_path / "stale-0001.db"

    upgrade_database(f"sqlite:///{db_path}", revision="0001_initial_store_schema")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("ALTER TABLE developers ADD COLUMN machine_serial_hash TEXT")
        conn.commit()
    finally:
        conn.close()

    upgrade_database(f"sqlite:///{db_path}")

    assert _sqlite_version(db_path) == "0003_replace_machine_serial_hash_with_id"
    columns = _sqlite_columns(db_path, "developers")
    assert "machine_serial_id" in columns
    assert "machine_serial_hash" not in columns
