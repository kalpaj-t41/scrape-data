"""
Collect Codex subagent task launches from session JSONL files.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from scrape_data.ecosystems.codex.sources import sessions as codex_sessions


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def _week_label(dt: datetime | None) -> str | None:
    if not dt:
        return None
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _too_old(path: Path, since: datetime) -> bool:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc) < since
    except Exception:
        return False


def _loads_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        data = json.loads(value)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _iter_session_records(path: Path) -> list[dict]:
    try:
        lines = path.read_text(errors="replace").splitlines()
    except Exception:
        return []
    records: list[dict] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if isinstance(rec, dict):
            records.append(rec)
    return records


def _session_id(records: list[dict], path: Path) -> str:
    for rec in records:
        if rec.get("type") == "session_meta":
            payload = rec.get("payload") or {}
            if payload.get("id"):
                return payload["id"]
    return path.stem


def _subagent_meta(records: list[dict], path: Path) -> dict | None:
    for rec in records:
        if rec.get("type") != "session_meta":
            continue
        payload = rec.get("payload") or {}
        if payload.get("thread_source") != "subagent":
            return None
        return {
            "subagent_id": payload.get("id") or path.stem,
            "nickname": payload.get("agent_nickname"),
            "parent_thread_id": payload.get("parent_thread_id"),
        }
    return None


def _completion_meta(records: list[dict]) -> dict:
    last_agent_message = None
    completion: dict = {}
    for rec in records:
        if rec.get("type") != "event_msg":
            continue
        payload = rec.get("payload") or {}
        if payload.get("type") == "agent_message":
            message = payload.get("message")
            if isinstance(message, str) and message.strip():
                last_agent_message = message
            continue
        if payload.get("type") != "task_complete":
            continue
        for key in (
            "started_at",
            "completed_at",
            "duration_ms",
            "time_to_first_token_ms",
            "last_agent_message",
        ):
            if key in payload:
                completion[key] = payload.get(key)
        if last_agent_message and "last_agent_message" not in completion:
            completion["last_agent_message"] = last_agent_message
    return completion


def _subagent_lookup(files: list[Path]) -> dict[str, dict]:
    lookup: dict[str, dict] = {}
    for path in files:
        records = _iter_session_records(path)
        meta = _subagent_meta(records, path)
        if not meta:
            continue
        completion = _completion_meta(records)
        meta.update(completion)
        subagent_id = meta.get("subagent_id")
        if subagent_id:
            lookup[subagent_id] = meta
    return lookup


def _parse_parent_tasks(path: Path, developer_key: str, subagents: dict[str, dict]) -> dict:
    records = _iter_session_records(path)
    if not records or _subagent_meta(records, path):
        return {}

    session_id = _session_id(records, path)
    pending: dict[str, dict] = {}
    tasks: list[dict] = []
    agent_names: list[str] = []

    for rec in records:
        if rec.get("type") != "response_item":
            continue
        payload = rec.get("payload") or {}
        ptype = payload.get("type")
        call_id = payload.get("call_id")
        if (
            ptype == "function_call"
            and payload.get("name") == "spawn_agent"
            and payload.get("namespace") == "multi_agent_v1"
        ):
            args = _loads_dict(payload.get("arguments"))
            ts_dt = _parse_iso(rec.get("timestamp"))
            if not call_id:
                call_id = f"{session_id}:{len(pending)}"
            pending[call_id] = {
                "task_id": None,
                "agent_name": None,
                "task_description": args.get("message"),
                "status": "started",
                "enqueued_at": ts_dt.isoformat() if ts_dt else rec.get("timestamp"),
                "week": _week_label(ts_dt),
            }
            continue

        if ptype != "function_call_output" or not call_id or call_id not in pending:
            continue
        output = _loads_dict(payload.get("output") or payload.get("content"))
        task = pending.pop(call_id)
        agent_id = output.get("agent_id")
        nickname = output.get("nickname")
        task["task_id"] = agent_id
        task["agent_name"] = nickname
        if nickname and nickname not in agent_names:
            agent_names.append(nickname)
        completion = subagents.get(agent_id) if agent_id else None
        if completion:
            task["status"] = "completed"
            task["subagent_session_id"] = completion.get("subagent_id")
            for key in (
                "started_at",
                "completed_at",
                "duration_ms",
                "time_to_first_token_ms",
                "last_agent_message",
            ):
                if key in completion:
                    task[key] = completion[key]
        tasks.append(task)

    tasks.extend(pending.values())
    for task in tasks:
        name = task.get("agent_name")
        if name and name not in agent_names:
            agent_names.append(name)

    if not tasks:
        return {}

    return {
        "session_id": session_id,
        "developer_key": developer_key,
        "ai_title": None,
        "agent_names": agent_names,
        "tasks": tasks,
        "background_tasks": [],
    }


def collect(
    developer_map: list[dict],
    processed_sessions: set[str] | None = None,
    since: datetime | None = None,
    home: Path | None = None,
) -> dict[str, dict]:
    processed_sessions = processed_sessions or set()
    results: dict[str, dict] = {}

    for codex_dir in sorted(codex_sessions.find_codex_dirs(home), key=str):
        key, _name, _email, _serial_id = codex_sessions._developer_key_for(codex_dir, home=home)
        files = list((codex_dir / "sessions").glob("**/*.jsonl"))
        parent_files = [
            path
            for path in files
            if not since or not _too_old(path, since)
        ]
        subagents = _subagent_lookup(files)
        for jsonl_file in parent_files:
            data = _parse_parent_tasks(jsonl_file, key, subagents)
            if not data:
                continue
            session_id = data["session_id"]
            if not since and session_id in processed_sessions:
                continue
            results[session_id] = data

    return results
