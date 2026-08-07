"""
Parse Codex session JSONL files into Codex-native normalized records.
"""

import base64
import json
import logging
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scrape_data.collectors import discover
from scrape_data.collectors import machine_identity

logger = logging.getLogger(__name__)

SOURCE = "codex"
_MAX_GAP_S = 600.0  # 10 min — split a segment here (user walked away mid-turn).
_GIT_COMMIT_RE = re.compile(r"\bgit\s+commit\b")
_GIT_PUSH_RE = re.compile(r"\bgit\s+push\b")
_EXIT_CODE_RE = re.compile(r"exited with code\s+(\d+)")
_PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File:\s+(.+)$")
_PATH_HINT_RE = re.compile(
    r"(?:(?:^|[\s'\"=:(\[]))(?P<path>(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+(?:\.[A-Za-z0-9_.-]+)+)"
)
_REMOTE_RE = re.compile(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$")


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def _week_of(dt: datetime | None) -> str | None:
    if not dt:
        return None
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _tool_flags(tool_counts: Counter) -> dict:
    names = " ".join(tool_counts).lower()
    return {
        "uses_task_agent": any(n in tool_counts for n in ("spawn_agent", "task", "agent")),
        "uses_mcp": any(k.startswith("mcp") or "mcp__" in k for k in tool_counts),
        "uses_web_search": "web_search" in names or "browser_search" in names,
        "uses_web_fetch": "web_fetch" in names or "fetch" in tool_counts,
    }


def _iter_texts(value) -> list[str]:
    out: list[str] = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for nested in value.values():
            out.extend(_iter_texts(nested))
    elif isinstance(value, list):
        for nested in value:
            out.extend(_iter_texts(nested))
    return out


def _extract_paths_from_text(text: str) -> set[str]:
    paths: set[str] = set()
    for line in text.splitlines():
        match = _PATCH_FILE_RE.match(line.strip())
        if match:
            paths.add(match.group(1).strip())
        for hint in _PATH_HINT_RE.finditer(line):
            paths.add(hint.group("path").strip())
    return paths


def _patch_stats_from_payload(value) -> tuple[int, int, set[str]]:
    added = removed = 0
    files: set[str] = set()
    for text in _iter_texts(value):
        for line in text.splitlines():
            stripped = line.rstrip()
            if stripped.startswith("*** "):
                match = _PATCH_FILE_RE.match(stripped)
                if match:
                    files.add(match.group(1).strip())
            elif stripped.startswith("+") and not stripped.startswith("+++"):
                added += 1
            elif stripped.startswith("-") and not stripped.startswith("---"):
                removed += 1
        files.update(_extract_paths_from_text(text))
    return added, removed, files


def _lang_counts(paths: set[str]) -> Counter:
    langs: Counter = Counter()
    for path in paths:
        suffix = Path(path).suffix.lower().lstrip(".")
        if suffix:
            langs[suffix] += 1
    return langs


def _team_label(org: str | None, project: str | None) -> str | None:
    if org and project:
        return f"{org}/{project}"
    return org or project


def _extract_git_meta(payload: dict) -> tuple[str | None, str | None]:
    direct_org = payload.get("git_org") or payload.get("gitOrg") or payload.get("repo_owner")
    direct_project = payload.get("git_project") or payload.get("gitProject") or payload.get("repo_name")
    if direct_org or direct_project:
        return direct_org, direct_project

    for key in ("git", "repo", "repository", "project"):
        value = payload.get(key)
        if not isinstance(value, dict):
            continue
        org = (
            value.get("org")
            or value.get("owner")
            or value.get("namespace")
            or value.get("git_org")
            or value.get("gitOrg")
        )
        project = (
            value.get("project")
            or value.get("repo")
            or value.get("name")
            or value.get("git_project")
            or value.get("gitProject")
        )
        if not org or not project:
            repo_url = value.get("repository_url") or value.get("repositoryUrl") or value.get("remote_url")
            if isinstance(repo_url, str):
                match = _REMOTE_RE.search(repo_url)
                if match:
                    org = org or match.group(1)
                    project = project or match.group(2)
        if org or project:
            return org, project

    repo_url = payload.get("repository_url") or payload.get("repositoryUrl") or payload.get("remote_url")
    if isinstance(repo_url, str):
        match = _REMOTE_RE.search(repo_url)
        if match:
            return match.group(1), match.group(2)

    return None, None


def _decode_jwt_payload(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload = parts[1]
        payload += "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload.encode("utf-8"))
        data = json.loads(decoded.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _codex_account_identity(codex_dir: Path) -> tuple[str | None, str | None]:
    auth_path = codex_dir / "auth.json"
    try:
        data = json.loads(auth_path.read_text())
    except Exception:
        return None, None
    tokens = data.get("tokens")
    if not isinstance(tokens, dict):
        return None, None
    token = tokens.get("id_token") or tokens.get("idToken")
    if not isinstance(token, str) or not token:
        return None, None
    payload = _decode_jwt_payload(token)
    name = payload.get("name")
    email = payload.get("email")
    return (
        str(name).strip() or None if isinstance(name, str) else None,
        str(email).strip() or None if isinstance(email, str) else None,
    )


def parse_session(path: Path, developer_key: str, codex_dir: str) -> dict | None:
    try:
        lines = path.read_text(errors="replace").splitlines()
    except Exception:
        return None

    session_id: str | None = None
    project_path: str | None = None
    git_org: str | None = None
    git_project: str | None = None
    start_dt: datetime | None = None
    last_prompt_dt: datetime | None = None
    thread_source: str | None = None
    parent_thread_id: str | None = None
    agent_nickname: str | None = None
    agent_role: str | None = None
    agent_depth: int | None = None
    is_subagent = False

    user_msgs = 0
    assistant_msgs = 0
    tool_counts: Counter = Counter()
    languages: Counter = Counter()
    input_tokens = 0
    output_tokens = 0
    lines_added = lines_removed = 0
    touched_files: set[str] = set()
    git_commits = git_pushes = 0
    tool_errors = 0
    user_interruptions = 0

    cur_collab: str | None = None
    cur_approval: str | None = None
    cur_turn_id: str | None = None
    legacy_user_format = False

    pending_user: dict | None = None
    turn_events: list[dict] = []
    busy_segments: list[dict] = []
    task_started_at: dict[str, datetime] = {}
    task_completed_at: dict[str, datetime] = {}
    response_times: list[float] = []
    last_final_dt: datetime | None = None
    all_ts: list[datetime] = []

    def emit_segment(start: datetime | None, end: datetime | None) -> None:
        if not start or not end or end <= start:
            return
        busy_segments.append(
            {
                "session_id": session_id,
                "developer_key": developer_key,
                "start_ts": start.isoformat(),
                "end_ts": end.isoformat(),
                "is_sidechain": is_subagent,
            }
        )

    def mark_activity(dt: datetime | None) -> None:
        if pending_user is None or dt is None:
            return
        seg_start = pending_user.get("seg_start")
        last = pending_user.get("seg_last")
        if (
            seg_start is not None
            and last is not None
            and dt > last
            and (dt - last).total_seconds() > _MAX_GAP_S
        ):
            emit_segment(seg_start, last)
            pending_user["seg_start"] = dt
            pending_user["seg_last"] = dt
            return
        if last is None or dt > last:
            pending_user["seg_last"] = dt

    def turn_segment_start(turn_id: str | None, user_dt: datetime | None) -> datetime | None:
        task_start = task_started_at.get(turn_id) if turn_id else None
        if task_start and user_dt and 0 <= (user_dt - task_start).total_seconds() <= _MAX_GAP_S:
            return task_start
        return user_dt

    def close_turn(assistant_dt: datetime | None, *, complete_dt: datetime | None = None) -> None:
        nonlocal pending_user
        if pending_user is None:
            return
        user_dt = pending_user["ts"]
        turn_id = pending_user.get("turn_id")
        resolved_complete_dt = complete_dt or (task_completed_at.get(turn_id) if turn_id else None)
        agent_ms = None
        if user_dt and assistant_dt:
            diff = (assistant_dt - user_dt).total_seconds() * 1000
            if 0 < diff < 600_000:
                agent_ms = round(diff, 1)
            elif diff >= 600_000:
                agent_ms = 600_000
        turn_events.append(
            {
                "session_id": session_id,
                "developer_key": developer_key,
                "user_ts": user_dt.isoformat() if user_dt else None,
                "assistant_ts": assistant_dt.isoformat() if assistant_dt else None,
                "agent_ms": agent_ms,
                "is_sidechain": is_subagent,
                "approval_policy": pending_user["approval_policy"],
                "collaboration_mode": pending_user["collaboration_mode"],
                "tool_uses": pending_user["tool_uses"],
                "agent_colors_in_session": 0,
            }
        )
        seg_end = resolved_complete_dt or pending_user.get("seg_last") or assistant_dt
        seg_start = pending_user.get("seg_start") or user_dt
        emit_segment(seg_start, seg_end)
        pending_user = None

    def start_user_turn(user_dt: datetime | None) -> None:
        """Start a turn for either supported Codex user-message encoding.

        Older Codex versions emit ``event_msg/user_message`` and newer versions
        emit ``response_item/message(role=user)``.  Some files contain both
        records for the same prompt, so matching timestamps are treated as a
        mirrored duplicate rather than a second turn.
        """
        nonlocal pending_user, user_msgs, last_prompt_dt, last_final_dt
        if pending_user is not None and pending_user.get("ts") == user_dt:
            return
        user_msgs += 1
        if user_dt and (last_prompt_dt is None or user_dt > last_prompt_dt):
            last_prompt_dt = user_dt
        if pending_user is not None:
            close_turn(pending_user.get("assistant_dt"))
        if last_final_dt and user_dt and user_dt > last_final_dt:
            gap = (user_dt - last_final_dt).total_seconds()
            if 0 < gap < 86_400:
                response_times.append(round(gap, 1))
            last_final_dt = None
        pending_user = {
            "ts": user_dt,
            "turn_id": cur_turn_id,
            "approval_policy": cur_approval,
            "collaboration_mode": cur_collab,
            "tool_uses": [],
            "answered": False,
            "seg_start": turn_segment_start(cur_turn_id, user_dt),
            "seg_last": user_dt,
        }

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue

        rtype = rec.get("type")
        payload = rec.get("payload") or {}
        ts = _parse_iso(rec.get("timestamp"))
        if ts:
            all_ts.append(ts)

        if rtype == "session_meta":
            session_id = payload.get("id") or path.stem
            project_path = payload.get("cwd") or project_path
            payload_org, payload_project = _extract_git_meta(payload)
            git_org = payload_org or git_org
            git_project = payload_project or git_project
            start_dt = _parse_iso(payload.get("timestamp")) or start_dt
            thread_source = payload.get("thread_source") or thread_source
            parent_thread_id = payload.get("parent_thread_id") or parent_thread_id
            agent_nickname = payload.get("agent_nickname") or agent_nickname
            source_meta = payload.get("source") or {}
            if not isinstance(source_meta, dict):
                source_meta = {}
            subagent_meta = source_meta.get("subagent") or {}
            if not isinstance(subagent_meta, dict):
                subagent_meta = {}
            thread_spawn = subagent_meta.get("thread_spawn") or {}
            if not isinstance(thread_spawn, dict):
                thread_spawn = {}
            if isinstance(thread_spawn, dict):
                agent_role = thread_spawn.get("agent_role") or agent_role
                agent_depth = thread_spawn.get("agent_depth", agent_depth)
            is_subagent = bool(thread_source == "subagent" or thread_spawn)
            continue

        if rtype == "turn_context":
            cur_turn_id = payload.get("turn_id") or cur_turn_id
            cur_approval = (
                payload.get("approval_policy")
                or (payload.get("sandbox_policy") or {}).get("type")
                or cur_approval
            )
            collab = payload.get("collaboration_mode") or {}
            cur_collab = collab.get("mode") or cur_collab
            project_path = payload.get("cwd") or project_path
            continue

        if rtype == "event_msg":
            etype = payload.get("type")
            if etype == "task_started":
                tid = payload.get("turn_id") or cur_turn_id
                started = payload.get("started_at")
                turn_start = (
                    datetime.fromtimestamp(started, tz=timezone.utc)
                    if isinstance(started, (int, float))
                    else ts
                )
                if tid and turn_start:
                    task_started_at[tid] = turn_start
                    cur_turn_id = tid
                continue

            if etype == "task_complete":
                tid = payload.get("turn_id") or cur_turn_id
                completed = payload.get("completed_at")
                turn_end = (
                    datetime.fromtimestamp(completed, tz=timezone.utc)
                    if isinstance(completed, (int, float))
                    else ts
                )
                if tid and turn_end:
                    task_completed_at[tid] = turn_end
                mark_activity(turn_end or ts)
                pending_tid = pending_user.get("turn_id") if pending_user is not None else None
                if pending_user is not None and (
                    (tid and pending_tid == tid)
                    or (tid and pending_tid is None and tid in task_started_at)
                    or (tid is None and pending_tid is None)
                ):
                    close_turn(pending_user.get("assistant_dt"), complete_dt=turn_end)
                continue

            if etype == "turn_aborted":
                user_interruptions += 1
                continue

            if etype == "patch_apply_end":
                added, removed, files = _patch_stats_from_payload(payload)
                lines_added += added
                lines_removed += removed
                touched_files.update(files)
                languages.update(_lang_counts(files))
                mark_activity(ts)
                continue

            if etype == "user_message":
                legacy_user_format = True
                start_user_turn(ts)
                continue

            if etype == "agent_message":
                if payload.get("phase") == "final_answer" and ts:
                    last_final_dt = ts
                mark_activity(ts)
                if pending_user is not None and not pending_user.get("answered"):
                    pending_user["answered"] = True
                    pending_user["assistant_dt"] = ts
                continue

            if etype == "token_count":
                info = payload.get("info")
                if isinstance(info, dict):
                    usage = info.get("total_token_usage") or {}
                    input_tokens = max(input_tokens, usage.get("input_tokens", 0) or 0)
                    output_tokens = max(output_tokens, usage.get("output_tokens", 0) or 0)
                mark_activity(ts)
                continue

            mark_activity(ts)
            continue

        if rtype == "response_item":
            ptype = payload.get("type")
            if ptype == "message":
                role = payload.get("role")
                if role == "user":
                    start_user_turn(ts)
                elif role == "assistant":
                    assistant_msgs += 1
                    if (
                        not legacy_user_format
                        and pending_user is not None
                        and not pending_user.get("answered")
                    ):
                        pending_user["answered"] = True
                        pending_user["assistant_dt"] = ts
                mark_activity(ts)
                continue

            if ptype in ("function_call", "custom_tool_call"):
                name = payload.get("name") or "unknown"
                tool_counts[name] += 1
                if pending_user is not None:
                    pending_user["tool_uses"].append(name)
                args = payload.get("arguments") or payload.get("input") or payload.get("content") or ""
                if name == "apply_patch":
                    added, removed, files = _patch_stats_from_payload(args)
                    lines_added += added
                    lines_removed += removed
                    touched_files.update(files)
                    languages.update(_lang_counts(files))
                elif name in ("exec_command", "shell", "local_shell"):
                    arg_text = "\n".join(_iter_texts(args))
                    if _GIT_COMMIT_RE.search(arg_text):
                        git_commits += 1
                    if _GIT_PUSH_RE.search(arg_text):
                        git_pushes += 1
                mark_activity(ts)
                continue

            if ptype in ("function_call_output", "custom_tool_call_output"):
                out = payload.get("output") or payload.get("content") or ""
                out_text = "\n".join(_iter_texts(out))
                match = _EXIT_CODE_RE.search(out_text)
                if match and match.group(1) != "0":
                    tool_errors += 1
                added, removed, files = _patch_stats_from_payload(out)
                lines_added += added
                lines_removed += removed
                touched_files.update(files)
                languages.update(_lang_counts(files))
                mark_activity(ts)
                continue

            mark_activity(ts)

    if pending_user is not None:
        close_turn(pending_user.get("assistant_dt"))

    if not session_id:
        return None
    if not start_dt:
        start_dt = all_ts[0] if all_ts else None

    end_dt = all_ts[-1] if all_ts else start_dt
    duration_min = 0
    if start_dt and end_dt and end_dt > start_dt:
        duration_min = int((end_dt - start_dt).total_seconds() // 60)

    session_meta = {
        "session_id": session_id,
        "developer_key": developer_key,
        "claude_dir": codex_dir,
        "codex_dir": codex_dir,
        "approval_policy": cur_approval,
        "collaboration_mode": cur_collab,
        "account_type": SOURCE,
        "source": SOURCE,
        "thread_source": thread_source,
        "is_subagent": is_subagent,
        "parent_thread_id": parent_thread_id,
        "agent_nickname": agent_nickname,
        "agent_role": agent_role,
        "agent_depth": agent_depth,
        "project_path": project_path,
        "git_org": git_org,
        "git_project": git_project,
        "team": _team_label(git_org, git_project),
        "start_time": start_dt.isoformat() if start_dt else None,
        "start_dt": start_dt,
        "week": _week_of(start_dt),
        "date": start_dt.date().isoformat() if start_dt else None,
        "duration_minutes": duration_min,
        "user_message_count": user_msgs,
        "assistant_message_count": assistant_msgs,
        "tool_counts": dict(tool_counts),
        "languages": dict(languages),
        "lines_added": lines_added,
        "lines_removed": lines_removed,
        "files_modified": len(touched_files),
        "git_commits": git_commits,
        "git_pushes": git_pushes,
        "last_prompt_ts": last_prompt_dt.isoformat() if last_prompt_dt else None,
        "user_interruptions": user_interruptions,
        "user_response_times": response_times,
        "tool_errors": tool_errors,
        **_tool_flags(tool_counts),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    return {
        "session_meta": session_meta,
        "turn_events": turn_events,
        "busy_segments": busy_segments,
    }


def find_codex_dirs(home: Path | None = None) -> list[Path]:
    base = home or Path.home()
    dirs: list[Path] = []
    try:
        for entry in base.iterdir():
            if (
                entry.name.startswith(".codex")
                and not _is_broken_codex_dir(entry)
                and entry.is_dir()
                and (entry / "sessions").exists()
            ):
                dirs.append(entry)
    except Exception:
        pass
    return sorted(dirs)


def _is_broken_codex_dir(path: Path) -> bool:
    return ".codex.broken." in path.name


def _is_session_file_under(root: Path, path: Path) -> bool:
    try:
        rel = path.resolve().relative_to(root.resolve())
    except Exception:
        return False
    if path.suffix != ".jsonl":
        return False
    parts = rel.parts
    if not parts:
        return False
    return parts[0] in ("sessions", "archived_sessions")


def owning_codex_dir(path: Path, home: Path | None = None) -> Path | None:
    candidate = Path(path)
    for codex_dir in find_codex_dirs(home):
        if _is_session_file_under(codex_dir, candidate):
            return codex_dir
    return None


def _developer_key_for(
    codex_dir: Path,
    *,
    home: Path | None = None,
    allow_machine_identity_create: bool = False,
) -> tuple[str, str | None, str | None, str | None]:
    name, email = _codex_account_identity(codex_dir)
    serial_id = machine_identity.machine_serial_id(
        allow_create=allow_machine_identity_create,
    )
    if email:
        return discover._sha256(email), name, email, serial_id

    if serial_id:
        return machine_identity.serial_fallback_key(serial_id), name, email, serial_id

    import socket

    return discover._sha256(socket.gethostname() + str(codex_dir)), name, None, None


def augment_developer_map(developer_map: list[dict], home: Path | None = None) -> list[dict]:
    by_key = {dev["developer_key"]: dev for dev in developer_map}
    for codex_dir in find_codex_dirs(home):
        key, name, email, serial_id = _developer_key_for(
            codex_dir,
            home=home,
            allow_machine_identity_create=False,
        )
        dev = by_key.get(key)
        if dev is None:
            dev = {
                "developer_key": key,
                "name": name,
                "email": email,
                "machine_serial_id": serial_id,
                "claude_dirs": [],
                "codex_dirs": [],
            }
            by_key[key] = dev
            developer_map.append(dev)
        codex_dirs = dev.setdefault("codex_dirs", [])
        if str(codex_dir) not in codex_dirs:
            codex_dirs.append(str(codex_dir))
        claude_dirs = dev.setdefault("claude_dirs", [])
        if str(codex_dir) not in claude_dirs:
            claude_dirs.append(str(codex_dir))
        if not dev.get("name") and name:
            dev["name"] = name
        if not dev.get("email") and email:
            dev["email"] = email
        if not dev.get("machine_serial_id") and serial_id:
            dev["machine_serial_id"] = serial_id
    return developer_map


def _too_old(path: Path, since: datetime) -> bool:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc) < since
    except Exception:
        return False


def collect(
    developer_map: list[dict] | None = None,
    processed_sessions: set[str] | None = None,
    since: datetime | None = None,
    home: Path | None = None,
) -> dict:
    processed_sessions = processed_sessions or set()
    email_to_key = {}
    if developer_map:
        for dev in developer_map:
            if dev.get("email"):
                email_to_key[dev["email"].strip().lower()] = dev["developer_key"]

    session_metas: list[dict] = []
    turn_events: list[dict] = []
    busy_segments: list[dict] = []
    seen_session_ids: set[str] = set()

    for codex_dir in sorted(find_codex_dirs(home), key=str):
        key, _name, email, _serial_id = _developer_key_for(codex_dir, home=home)
        if email and email.strip().lower() in email_to_key:
            key = email_to_key[email.strip().lower()]

        for jsonl_file in (codex_dir / "sessions").glob("**/*.jsonl"):
            if since and _too_old(jsonl_file, since):
                continue
            parsed = parse_session(jsonl_file, key, str(codex_dir))
            if not parsed:
                continue
            session_id = parsed["session_meta"]["session_id"]
            if session_id in seen_session_ids:
                continue
            if not since and session_id in processed_sessions:
                continue
            seen_session_ids.add(session_id)
            session_metas.append(parsed["session_meta"])
            turn_events.extend(parsed["turn_events"])
            busy_segments.extend(parsed["busy_segments"])

    return {
        "session_metas": session_metas,
        "turn_events": turn_events,
        "busy_segments": busy_segments,
    }


def collect_one(
    path: str | Path,
    developer_map: list[dict] | None = None,
    home: Path | None = None,
) -> dict:
    session_path = Path(path)
    codex_dir = owning_codex_dir(session_path, home=home)
    if codex_dir is None:
        return {"session_metas": [], "turn_events": [], "busy_segments": []}

    email_to_key = {}
    if developer_map:
        for dev in developer_map:
            email = (dev.get("email") or "").strip().lower()
            if email:
                email_to_key[email] = dev["developer_key"]

    key, _name, email, _serial_id = _developer_key_for(codex_dir, home=home)
    if email and email.strip().lower() in email_to_key:
        key = email_to_key[email.strip().lower()]

    parsed = parse_session(session_path, key, str(codex_dir))
    if not parsed:
        return {"session_metas": [], "turn_events": [], "busy_segments": []}

    return {
        "session_metas": [parsed["session_meta"]],
        "turn_events": parsed["turn_events"],
        "busy_segments": parsed["busy_segments"],
    }
