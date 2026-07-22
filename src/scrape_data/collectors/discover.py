"""
Discover all .claude* directories on the machine and build a developer identity map.

Output schema:
  {
    "developer_key": str,       # SHA-256(email) or fallback identity hash — stable ID
    "name":          str | None,
    "email":         str | None,
    "machine_serial_id": str | None,
    "claude_dirs":   [str, ...] # Claude roots belonging to this developer
    "codex_dirs":    [str, ...] # Codex roots belonging to this developer
  }
"""

import hashlib
import json
import logging
import os
import socket
import subprocess
from pathlib import Path

from . import machine_identity as _machine_identity_module

logger = logging.getLogger(__name__)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.strip().encode()).hexdigest()


def _git_identity(cwd: str | None = None) -> tuple[str | None, str | None]:
    """Return (name, email) from git config in cwd, or global git config."""
    name = email = None
    for field, key in [("name", "user.name"), ("email", "user.email")]:
        try:
            val = subprocess.check_output(
                ["git", "config", key],
                cwd=cwd or ".",
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=2,
            ).strip()
            if field == "name":
                name = val or None
            else:
                email = val or None
        except Exception:
            pass
    return name, email


def _decode_project_path(dir_name: str) -> str | None:
    """
    Reconstruct a filesystem path from Claude Code's encoded project directory name.

    Linux/macOS: -home-kalpaj-Documents-foo  → /home/kalpaj/Documents/foo
    Windows    : -C--Users-kalpaj-foo        → C:\\Users\\kalpaj\\foo
                 (Claude encodes C:\\ as -C- and \\ as -)
    """
    if not dir_name.startswith("-"):
        return None

    # Windows: encoded path starts with a drive letter pattern like -C- or -D-
    import re
    win_match = re.match(r"^-([A-Za-z])-(.+)$", dir_name)
    if win_match and os.name == "nt":
        drive = win_match.group(1).upper()
        rest  = win_match.group(2).replace("-", "\\")
        return f"{drive}:\\{rest}"

    # Unix: leading - becomes /, remaining - become /
    return "/" + dir_name[1:].replace("-", "/")


def _read_claude_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def _claude_account_identity(home: Path | None = None) -> tuple[str | None, str | None]:
    """Return (name, email) from the user-level ~/.claude.json account state file."""
    base = home or Path.home()
    data = _read_claude_json(base / ".claude.json")
    account = data.get("oauthAccount")
    if not isinstance(account, dict):
        return None, None
    name = account.get("displayName")
    email = account.get("emailAddress")
    return (
        str(name).strip() or None if isinstance(name, str) else None,
        str(email).strip() or None if isinstance(email, str) else None,
    )


def _fallback_key(
    *,
    email: str | None,
    fallback_token: str,
    machine_serial_id: str | None,
) -> str:
    if email:
        return _sha256(email)
    if machine_serial_id:
        return _machine_identity_module.serial_fallback_key(machine_serial_id)
    return _sha256(fallback_token)


def _developer_key_from_dir(
    claude_dir: Path,
    *,
    home: Path | None = None,
    machine_identity_path: Path | None = None,
    allow_machine_identity_create: bool = True,
) -> tuple[str, str | None, str | None, str | None]:
    """
    Derive developer_key for a given .claude* directory.
    Priority: Claude account email → machine serial id → hostname fallback.
    Returns (developer_key, name, email, machine_serial_id).
    """
    name, email = _claude_account_identity(home=home)

    machine_serial_id = _machine_identity_module.machine_serial_id(
        machine_identity_path,
        allow_create=allow_machine_identity_create,
    )

    hostname = socket.gethostname()
    return (
        _fallback_key(
            email=email,
            fallback_token=hostname + str(claude_dir),
            machine_serial_id=machine_serial_id,
        ),
        name,
        email,
        machine_serial_id,
    )


def find_claude_dirs(home: Path | None = None) -> list[Path]:
    """Return all claude data directories for the current user (cross-platform)."""
    base = home or Path.home()
    dirs = []

    # Linux / macOS: ~/.claude, ~/.claude-work, ~/.claude-personal, etc.
    for entry in base.iterdir():
        if entry.name.startswith(".claude") and entry.is_dir():
            dirs.append(entry)

    # Windows: %APPDATA%\Claude  (Electron default for Claude Code)
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            win_dir = Path(appdata) / "Claude"
            if win_dir.is_dir() and win_dir not in dirs:
                dirs.append(win_dir)

    return sorted(dirs)


def build_developer_map(
    home: Path | None = None,
    *,
    machine_identity_path: Path | None = None,
    allow_machine_identity_create: bool = False,
) -> list[dict]:
    """
    Build a list of developer identity records, one per unique developer_key.
    Merges multiple .claude* dirs that belong to the same developer.
    """
    claude_dirs = find_claude_dirs(home)
    grouped: dict[str, dict] = {}

    for d in claude_dirs:
        key, name, email, machine_serial_id = _developer_key_from_dir(
            d,
            home=home,
            machine_identity_path=machine_identity_path,
            allow_machine_identity_create=allow_machine_identity_create,
        )
        if key not in grouped:
            grouped[key] = {
                "developer_key": key,
                "name": name,
                "email": email,
                "machine_serial_id": machine_serial_id,
                "claude_dirs": [],
                "codex_dirs": [],
            }
        grouped[key]["claude_dirs"].append(str(d))
        # Fill in name/email if missing
        if not grouped[key]["name"] and name:
            grouped[key]["name"] = name
        if not grouped[key]["email"] and email:
            grouped[key]["email"] = email
        if not grouped[key].get("machine_serial_id") and machine_serial_id:
            grouped[key]["machine_serial_id"] = machine_serial_id

    return list(grouped.values())


if __name__ == "__main__":
    import json as _json
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for dev in build_developer_map():
        logger.info(_json.dumps(dev, indent=2))
