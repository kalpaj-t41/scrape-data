from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_MACHINE_IDENTITY_PATH = Path.home() / ".claude-metrics-prod-final" / "machine_identity.json"
_INVALID_SERIALS = {
    "",
    "default string",
    "none",
    "not specified",
    "null",
    "oem",
    "system serial number",
    "to be filled by o.e.m.",
    "to be filled by oem",
    "unknown",
}
_MAC_SERIAL_RE = re.compile(r'"IOPlatformSerialNumber"\s*=\s*"([^"]+)"')


def _sha256(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode()).hexdigest()


def serial_fallback_key(serial: str) -> str:
    return _sha256(f"serial:{serial}")


def _normalize_serial(value: str | None) -> str | None:
    if not value:
        return None
    serial = value.strip()
    if not serial:
        return None
    if serial.lower() in _INVALID_SERIALS:
        return None
    return serial


def _cache_path(path: Path | None = None) -> Path:
    return (path or DEFAULT_MACHINE_IDENTITY_PATH).expanduser()


def _load_cache(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    serial = _normalize_serial(data.get("serial"))
    serial_hash = data.get("serial_hash")
    if not serial or not isinstance(serial_hash, str) or not serial_hash:
        return None
    return {
        "serial": serial,
        "serial_hash": serial_hash,
        "platform": data.get("platform"),
        "source": data.get("source"),
        "captured_at": data.get("captured_at"),
    }


def _run_serial_command(command: list[str], timeout: int = 10) -> str | None:
    try:
        output = subprocess.check_output(command, text=True, timeout=timeout)
    except Exception:
        return None
    return output


def _sudo_command_output(command: list[str], timeout: int = 15) -> str | None:
    try:
        if os.isatty(0):
            return _run_serial_command(["sudo", *command], timeout=timeout)
    except Exception:
        pass

    if (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and shutil.which("zenity"):
        with tempfile.NamedTemporaryFile("w", delete=False) as helper:
            helper.write("#!/bin/sh\nexec zenity --password --title='Authentication Required'\n")
            helper_path = Path(helper.name)
        try:
            helper_path.chmod(0o700)
            env = dict(os.environ)
            env["SUDO_ASKPASS"] = str(helper_path)
            return subprocess.check_output(
                ["sudo", "-A", *command],
                text=True,
                timeout=timeout,
                env=env,
            )
        except Exception:
            pass
        finally:
            helper_path.unlink(missing_ok=True)

    if shutil.which("pkexec"):
        return _run_serial_command(["pkexec", *command], timeout=timeout)
    return None


def _linux_identity() -> tuple[str | None, str | None]:
    sysfs_path = Path("/sys/class/dmi/id/product_serial")
    try:
        return _normalize_serial(sysfs_path.read_text()), "sysfs"
    except Exception:
        pass

    serial = _normalize_serial(_sudo_command_output(["cat", str(sysfs_path)]))
    if serial:
        return serial, "sudo-sysfs"

    serial = _normalize_serial(_sudo_command_output(["dmidecode", "-s", "system-serial-number"]))
    if serial:
        return serial, "dmidecode"
    return None, None


def _mac_identity() -> tuple[str | None, str | None]:
    output = _run_serial_command(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    if output:
        match = _MAC_SERIAL_RE.search(output)
        if match:
            serial = _normalize_serial(match.group(1))
            if serial:
                return serial, "ioreg"

    serial = _run_serial_command(["system_profiler", "SPHardwareDataType"])
    if serial:
        for line in serial.splitlines():
            if "serial number" in line.lower():
                _, _, raw = line.partition(":")
                normalized = _normalize_serial(raw)
                if normalized:
                    return normalized, "system_profiler"
    return None, None


def _windows_identity() -> tuple[str | None, str | None]:
    serial = _normalize_serial(
        _run_serial_command(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "(Get-CimInstance Win32_BIOS).SerialNumber",
        ]
        )
    )
    if serial:
        return serial, "powershell-cim"

    serial = _run_serial_command(["wmic", "bios", "get", "serialnumber"])
    if serial:
        lines = [line.strip() for line in serial.splitlines() if line.strip()]
        if len(lines) >= 2:
            normalized = _normalize_serial(lines[-1])
            if normalized:
                return normalized, "wmic"
    return None, None


def _capture_identity() -> dict | None:
    system = platform.system().lower()
    if system == "linux":
        serial, source = _linux_identity()
    elif system == "darwin":
        serial, source = _mac_identity()
    elif system == "windows" or os.name == "nt":
        serial, source = _windows_identity()
    else:
        serial, source = None, None
    if not serial or not source:
        return None
    return {
        "serial": serial,
        "serial_hash": _sha256(f"serial:{serial}"),
        "platform": system or os.name,
        "source": source,
        "captured_at": datetime.now(tz=timezone.utc).isoformat(),
    }


def get_machine_identity(
    path: Path | None = None,
    *,
    allow_create: bool = False,
) -> dict | None:
    cache_path = _cache_path(path)
    cached = _load_cache(cache_path)
    if cached is not None:
        return cached
    if not allow_create:
        return None

    captured = _capture_identity()
    if captured is None:
        return None

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(cache_path.suffix + ".tmp")
    tmp.write_text(json.dumps(captured, indent=2, sort_keys=True))
    tmp.replace(cache_path)
    return captured


def machine_serial_id(path: Path | None = None, *, allow_create: bool = False) -> str | None:
    identity = get_machine_identity(path, allow_create=allow_create)
    if not identity:
        return None
    value = identity.get("serial")
    return value if isinstance(value, str) and value else None


def machine_serial_hash(path: Path | None = None, *, allow_create: bool = False) -> str | None:
    identity = get_machine_identity(path, allow_create=allow_create)
    if not identity:
        return None
    value = identity.get("serial_hash")
    return value if isinstance(value, str) and value else None
