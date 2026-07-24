import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scrape_data.collectors import discover  # noqa: E402
from scrape_data.collectors.machine_identity import get_machine_identity  # noqa: E402
from scrape_data.central_store import _SQLiteStore  # noqa: E402
from scrape_data.ecosystems.codex.sources import sessions as codex_sessions  # noqa: E402


def test_machine_identity_cache_written_once(tmp_path: Path, monkeypatch):
    cache_path = tmp_path / ".claude-metrics-prod-final" / "machine_identity.json"
    calls = {"count": 0}

    def fake_capture():
        calls["count"] += 1
        return {
            "serial": "SER-001",
            "serial_hash": "hash-001",
            "platform": "linux",
            "source": "sudo-sysfs",
            "captured_at": "2026-07-14T00:00:00+00:00",
        }

    monkeypatch.setattr("scrape_data.collectors.machine_identity._capture_identity", fake_capture)

    first = get_machine_identity(cache_path, allow_create=True)
    second = get_machine_identity(cache_path, allow_create=True)

    assert first == second
    assert calls["count"] == 1
    assert json.loads(cache_path.read_text())["serial"] == "SER-001"


def test_build_developer_map_uses_machine_serial_when_git_email_missing(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    claude_dir = home / ".claude"
    (claude_dir / "projects").mkdir(parents=True)

    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: "SERIAL-123" if allow_create else None,
    )

    developer_map = discover.build_developer_map(
        home=home,
        machine_identity_path=tmp_path / "mid.json",
        allow_machine_identity_create=True,
    )

    assert len(developer_map) == 1
    assert developer_map[0]["developer_key"] == discover._machine_identity_module.serial_fallback_key("SERIAL-123")
    assert developer_map[0]["machine_serial_id"] == "SERIAL-123"
    assert developer_map[0]["email"] is None


def test_build_developer_map_uses_email_and_machine_identity_when_both_exist(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    claude_dir = home / ".claude"
    (claude_dir / "projects").mkdir(parents=True)
    (home / ".claude.json").write_text(json.dumps({
        "oauthAccount": {
            "displayName": "Claude Dev",
            "emailAddress": "claude@example.com",
        }
    }))

    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: "SERIAL-123" if allow_create else None,
    )

    developer_map = discover.build_developer_map(
        home=home,
        machine_identity_path=tmp_path / "mid.json",
        allow_machine_identity_create=True,
    )

    assert len(developer_map) == 1
    assert developer_map[0]["name"] == "Claude Dev"
    assert developer_map[0]["email"] == "claude@example.com"
    assert developer_map[0]["developer_key"] == discover._identity_key(
        email="claude@example.com",
        machine_serial_id="SERIAL-123",
        fallback_token="ignored",
    )
    assert developer_map[0]["machine_serial_id"] == "SERIAL-123"


def test_build_developer_map_falls_back_to_email_when_machine_identity_missing(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    claude_dir = home / ".claude"
    (claude_dir / "projects").mkdir(parents=True)
    (home / ".claude.json").write_text(json.dumps({
        "oauthAccount": {
            "displayName": "Claude Dev",
            "emailAddress": "claude@example.com",
        }
    }))

    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: None,
    )

    developer_map = discover.build_developer_map(
        home=home,
        machine_identity_path=tmp_path / "mid.json",
        allow_machine_identity_create=True,
    )

    assert len(developer_map) == 1
    assert developer_map[0]["developer_key"] == discover._sha256("claude@example.com")
    assert developer_map[0]["machine_serial_id"] is None


def test_identity_key_splits_same_email_across_different_machine_ids():
    assert discover._identity_key(
        email="claude@example.com",
        machine_serial_id="SERIAL-123",
        fallback_token="ignored",
    ) != discover._identity_key(
        email="claude@example.com",
        machine_serial_id="SERIAL-456",
        fallback_token="ignored",
    )


def test_build_developer_map_uses_machine_serial_when_claude_account_missing(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    claude_dir = home / ".claude"
    (claude_dir / "projects").mkdir(parents=True)
    calls = {"count": 0}

    def fake_machine_serial_id(path=None, allow_create=False):
        calls["count"] += 1
        return "SERIAL-123"

    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        fake_machine_serial_id,
    )

    developer_map = discover.build_developer_map(
        home=home,
        machine_identity_path=tmp_path / "mid.json",
        allow_machine_identity_create=True,
    )

    assert len(developer_map) == 1
    assert developer_map[0]["developer_key"] == discover._machine_identity_module.serial_fallback_key("SERIAL-123")
    assert developer_map[0]["name"] is None
    assert developer_map[0]["email"] is None
    assert developer_map[0]["machine_serial_id"] == "SERIAL-123"
    assert calls["count"] == 1


def test_build_developer_map_creates_machine_identity_by_default(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    claude_dir = home / ".claude"
    (claude_dir / "projects").mkdir(parents=True)
    calls = {"count": 0}

    def fake_machine_serial_id(path=None, allow_create=False):
        calls["count"] += 1
        assert allow_create is True
        return "SERIAL-123"

    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        fake_machine_serial_id,
    )

    developer_map = discover.build_developer_map(home=home, machine_identity_path=tmp_path / "mid.json")

    assert len(developer_map) == 1
    assert developer_map[0]["machine_serial_id"] == "SERIAL-123"
    assert developer_map[0]["developer_key"] == discover._machine_identity_module.serial_fallback_key("SERIAL-123")
    assert calls["count"] == 1


def test_codex_augment_developer_map_uses_machine_serial_fallback(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    codex_dir = home / ".codex"
    codex_dir.mkdir(parents=True)

    monkeypatch.setattr(codex_sessions, "find_codex_dirs", lambda home=None: [codex_dir])
    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: "SERIAL-XYZ",
    )

    augmented = codex_sessions.augment_developer_map([], home=home)

    assert augmented == [
        {
            "developer_key": codex_sessions.machine_identity.serial_fallback_key("SERIAL-XYZ"),
            "name": None,
            "email": None,
            "machine_serial_id": "SERIAL-XYZ",
            "claude_dirs": [],
            "codex_dirs": [str(codex_dir)],
        }
    ]


def test_codex_augment_developer_map_uses_email_and_machine_identity_when_both_exist(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    codex_dir = home / ".codex"
    codex_dir.mkdir(parents=True)
    auth_payload = {"email": "vedant.devam@think41.com", "name": "Vedant Devam Srivastava"}
    auth_token = ".".join([
        "header",
        _urlsafe_b64(json.dumps(auth_payload).encode("utf-8")),
        "sig",
    ])
    (codex_dir / "auth.json").write_text(json.dumps({
        "tokens": {"id_token": auth_token}
    }))

    monkeypatch.setattr(codex_sessions, "find_codex_dirs", lambda home=None: [codex_dir])
    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: "SERIAL-XYZ",
    )

    augmented = codex_sessions.augment_developer_map([], home=home)

    assert augmented == [
        {
            "developer_key": discover._identity_key(
                email="vedant.devam@think41.com",
                machine_serial_id="SERIAL-XYZ",
                fallback_token="ignored",
            ),
            "name": "Vedant Devam Srivastava",
            "email": "vedant.devam@think41.com",
            "machine_serial_id": "SERIAL-XYZ",
            "claude_dirs": [],
            "codex_dirs": [str(codex_dir)],
        }
    ]


def test_codex_collect_creates_machine_identity_before_developer_key(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    codex_dir = home / ".codex"
    session_dir = codex_dir / "sessions" / "2026" / "07" / "24"
    session_dir.mkdir(parents=True)
    session_path = session_dir / "session.jsonl"
    session_path.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "timestamp": "2026-07-24T09:00:00Z",
                        "type": "session_meta",
                        "payload": {"id": "session-1", "cwd": "/tmp/project"},
                    }
                ),
                json.dumps(
                    {
                        "timestamp": "2026-07-24T09:01:00Z",
                        "type": "event_msg",
                        "payload": {"type": "user_message", "message": "hello"},
                    }
                ),
            ]
        )
    )
    auth_payload = {"email": "vishnu@think41.com", "name": "Vishnu"}
    auth_token = ".".join([
        "header",
        _urlsafe_b64(json.dumps(auth_payload).encode("utf-8")),
        "sig",
    ])
    (codex_dir / "auth.json").write_text(json.dumps({"tokens": {"id_token": auth_token}}))

    monkeypatch.setattr(codex_sessions, "find_codex_dirs", lambda home=None: [codex_dir])
    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: "SERIAL-XYZ" if allow_create else None,
    )

    raw = codex_sessions.collect(home=home)

    assert raw["session_metas"][0]["developer_key"] == discover._identity_key(
        email="vishnu@think41.com",
        machine_serial_id="SERIAL-XYZ",
        fallback_token="ignored",
    )


def test_sqlite_upsert_developers_persists_machine_serial_id(tmp_path: Path):
    db_path = tmp_path / "central.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE session_metas (session_id TEXT PRIMARY KEY)")
    conn.execute(
        """
        CREATE TABLE developers (
            developer_key TEXT PRIMARY KEY,
            name TEXT,
            email TEXT,
            machine_serial_id TEXT,
            claude_dirs TEXT,
            pushed_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    store = _SQLiteStore(db_path)
    try:
        store.upsert_developers(
            [
                {
                    "developer_key": "serial-key-xyz",
                    "name": "Codex Dev",
                    "email": None,
                    "machine_serial_id": "SERIAL-XYZ",
                    "claude_dirs": ["/home/dev/.claude"],
                }
            ]
        )
        row = store._fetchall(
            "SELECT developer_key, machine_serial_id FROM developers WHERE developer_key = ?",
            ("serial-key-xyz",),
        )[0]
    finally:
        store.close()

    assert row == ("serial-key-xyz", "SERIAL-XYZ")


def _urlsafe_b64(data: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def test_codex_collect_one_keeps_machine_scoped_key_even_when_developer_map_has_same_email(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    codex_dir = home / ".codex"
    session_path = codex_dir / "sessions" / "2026" / "07" / "23" / "session.jsonl"
    session_path.parent.mkdir(parents=True)
    auth_payload = {"email": "shared@example.com", "name": "Shared User"}
    auth_token = ".".join([
        "header",
        _urlsafe_b64(json.dumps(auth_payload).encode("utf-8")),
        "sig",
    ])
    (codex_dir / "auth.json").write_text(json.dumps({"tokens": {"id_token": auth_token}}))
    session_path.write_text(json.dumps({
        "timestamp": "2026-07-23T10:00:00Z",
        "type": "session_meta",
        "payload": {"id": "S1", "timestamp": "2026-07-23T10:00:00Z", "cwd": "/tmp/project"},
    }) + "\n")

    monkeypatch.setattr(
        "scrape_data.collectors.machine_identity.machine_serial_id",
        lambda path=None, allow_create=False: "SERIAL-XYZ",
    )

    raw = codex_sessions.collect_one(
        session_path,
        developer_map=[
            {
                "developer_key": "legacy-email-key",
                "name": "Shared User",
                "email": "shared@example.com",
                "machine_serial_id": "SERIAL-OLD",
                "claude_dirs": [],
                "codex_dirs": [],
            }
        ],
        home=home,
    )

    assert raw["session_metas"][0]["developer_key"] == discover._identity_key(
        email="shared@example.com",
        machine_serial_id="SERIAL-XYZ",
        fallback_token="ignored",
    )
