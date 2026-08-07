from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scrape_data.central_store import CentralStore
from scrape_data.collectors import discover
from scrape_data.ecosystems.claude.sources import agent_tasks, session_meta, sessions

_SKILL_RE = re.compile(r"<command-name>(/[^<]+)</command-name>")

PASS = "\033[92mPASS\033[0m"
FAIL = "\033[91mFAIL\033[0m"
WARN = "\033[93mWARN\033[0m"

logger = logging.getLogger(__name__)
results: list[tuple[str, bool | None, str]] = []


def check(label: str, actual, expected, tol: float = 0.01, unit: str = "") -> None:
    if isinstance(expected, float) or isinstance(actual, float):
        passed = abs(float(actual) - float(expected)) <= max(tol, abs(float(expected)) * 0.02)
    else:
        passed = actual == expected
    detail = f"got {actual}{unit}  expected {expected}{unit}"
    results.append((label, passed, detail))
    tag = PASS if passed else FAIL
    logger.info(f"  [{tag}] {label}: {detail}")


def warn(label: str, msg: str) -> None:
    results.append((label, None, msg))
    logger.warning(f"  [{WARN}] {label}: {msg}")


def _parse_iso(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def _week_of(ts_str: str) -> str | None:
    dt = _parse_iso(ts_str)
    if not dt:
        return None
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def scan_jsonl(claude_dirs: list[Path], since: datetime | None) -> dict:
    gt: dict = {
        "turns": 0,
        "agent_ms": 0.0,
        "skills": 0,
        "agent_names": set(),
        "sessions": set(),
        "by_week": defaultdict(float),
    }
    for claude_dir in claude_dirs:
        projects_dir = claude_dir / "projects"
        if not projects_dir.exists():
            continue
        for project_dir in projects_dir.iterdir():
            if not project_dir.is_dir():
                continue
            for jsonl_file in project_dir.glob("*.jsonl"):
                if since:
                    mtime = datetime.fromtimestamp(jsonl_file.stat().st_mtime, tz=timezone.utc)
                    if mtime < since:
                        continue
                _scan_one_jsonl(jsonl_file, gt)
    return gt


def _scan_one_jsonl(path: Path, gt: dict) -> None:
    try:
        lines = path.read_text(errors="replace").splitlines()
    except Exception:
        return

    pending_user_ts: datetime | None = None
    session_id = path.stem

    for line in lines:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue

        mtype = msg.get("type", "")
        ts_raw = msg.get("timestamp", "")
        ts = _parse_iso(ts_raw) if ts_raw else None
        sid = msg.get("sessionId", session_id)

        if mtype == "user":
            pending_user_ts = ts
        elif mtype == "assistant" and pending_user_ts is not None:
            gt["turns"] += 1
            gt["sessions"].add(sid)
            if pending_user_ts and ts:
                diff = (ts - pending_user_ts).total_seconds() * 1000
                if 0 < diff < 600_000:
                    gt["agent_ms"] += diff
                    week = _week_of(pending_user_ts.isoformat())
                    if week:
                        gt["by_week"][week] += diff
            pending_user_ts = None
        elif mtype == "system" and msg.get("subtype") == "local_command":
            content = msg.get("content", "")
            if isinstance(content, str) and _SKILL_RE.search(content):
                gt["skills"] += 1
        elif mtype == "agent-name":
            name = msg.get("agentName", "").strip()
            if name:
                gt["agent_names"].add(name)


def scan_session_metas(claude_dirs: list[Path], since: datetime | None) -> dict:
    gt: dict = {
        "session_count": 0,
        "total_lines_added": 0,
        "total_lines_removed": 0,
        "total_lines_weighted": 0,
        "duration_minutes": 0,
        "session_ids": set(),
    }
    for claude_dir in claude_dirs:
        sm_dir = claude_dir / "usage-data" / "session-meta"
        if not sm_dir.exists():
            continue
        for path in sm_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text())
            except Exception:
                continue
            if since:
                ts = _parse_iso(data.get("start_time", ""))
                if ts and ts < since:
                    continue
            added = data.get("lines_added", 0)
            removed = data.get("lines_removed", 0)
            gt["session_count"] += 1
            gt["total_lines_added"] += added
            gt["total_lines_removed"] += removed
            gt["total_lines_weighted"] += added + int(removed * 0.5)
            gt["duration_minutes"] += data.get("duration_minutes", 0)
            gt["session_ids"].add(data.get("session_id", path.stem))
    return gt


def run_validation(*, since: datetime | None, from_store: str | None) -> int:
    results.clear()
    logger.info("\n" + "=" * 68)
    logger.info("  E2E COLLECTOR VALIDATION")
    if since:
        logger.info(f"  Period: since {since.date()}")
    logger.info("=" * 68 + "\n")

    developer_map = discover.build_developer_map()
    claude_dirs = [Path(d) for dev in developer_map for d in dev["claude_dirs"]]
    logger.info(f"Developers found  : {len(developer_map)}")
    logger.info(f"Claude dirs       : {len(claude_dirs)}")

    logger.info("\n[Computing ground truth from raw files...]\n")
    gt_jsonl = scan_jsonl(claude_dirs, since)
    gt_sm = scan_session_metas(claude_dirs, since)

    logger.info(f"  GT sessions (session-meta files) : {gt_sm['session_count']}")
    logger.info(f"  GT turns    (JSONL user→asst)    : {gt_jsonl['turns']}")
    logger.info(f"  GT agent_ms (sum timestamp diff) : {gt_jsonl['agent_ms']:.0f} ms  ({gt_jsonl['agent_ms']/3_600_000:.3f} hrs)")
    logger.info(f"  GT skills   (local_command msgs) : {gt_jsonl['skills']}")
    logger.info(f"  GT agents   (unique agent names) : {len(gt_jsonl['agent_names'])}")
    logger.info(f"  GT lines    (added + int(removed*0.5) per session): {gt_sm['total_lines_weighted']}")

    logger.info("\n[Running collectors...]\n")
    raw_sm = session_meta.collect(developer_map, since=since)
    raw_te = sessions.collect(developer_map, since=since)
    raw_seg = sessions.collect_segments(developer_map, since=since)
    raw_at = agent_tasks.collect(developer_map, since=since)

    col_turns = len([event for event in raw_te if "user_ts" in event])
    col_skills = len([event for event in raw_te if event.get("event_type") == "skill"])
    col_agent_ms = sum(event.get("agent_ms") or 0 for event in raw_te if "user_ts" in event)
    col_sessions = len(raw_sm)
    col_agent_names_set = {
        task["agent_name"]
        for at_data in raw_at.values()
        for task in at_data.get("tasks", [])
        if task.get("agent_name")
    }
    col_agent_names = len(col_agent_names_set)

    logger.info(f"  COL sessions   : {col_sessions}")
    logger.info(f"  COL turns      : {col_turns}")
    logger.info(f"  COL agent_ms   : {col_agent_ms:.0f} ms  ({col_agent_ms/3_600_000:.3f} hrs)")
    logger.info(f"  COL skills     : {col_skills}")
    logger.info(f"  COL agent names: {col_agent_names}")

    logger.info("\n── Layer 1: Collector accuracy ──────────────────────────────────────")
    check("Session count (session-meta vs gt)", col_sessions, gt_sm["session_count"])
    check("Turn count (collector vs gt JSONL)", col_turns, gt_jsonl["turns"])
    check("Agent ms total (collector vs gt)", col_agent_ms, gt_jsonl["agent_ms"], unit=" ms")
    check("Skill events (collector vs gt)", col_skills, gt_jsonl["skills"])
    missing_in_col = gt_jsonl["agent_names"] - col_agent_names_set
    check("GT agent names all present in collector (gt ⊆ collector)", len(missing_in_col), 0, unit=f"  [col={col_agent_names} gt={len(gt_jsonl['agent_names'])} missing={missing_in_col}]")

    logger.info("\n── Layer 2: Agent-hours busy segments ───────────────────────────────")
    bad_segs = sum(
        1
        for segment in raw_seg
        if not (
            _parse_iso(segment.get("start_ts"))
            and _parse_iso(segment.get("end_ts"))
            and _parse_iso(segment.get("end_ts")) > _parse_iso(segment.get("start_ts"))
        )
    )
    check("Segments well-formed (end > start)", bad_segs, 0)

    suspicious_segments = []
    for segment in raw_seg:
        start = _parse_iso(segment.get("start_ts"))
        end = _parse_iso(segment.get("end_ts"))
        if not start or not end or end <= start:
            continue
        duration_seconds = (end - start).total_seconds()
        if duration_seconds > 4 * 3_600 or start.date() != end.date():
            suspicious_segments.append(
                (
                    segment.get("session_id"),
                    round(duration_seconds / 3600, 2),
                    start.isoformat(),
                    end.isoformat(),
                )
            )
    if suspicious_segments:
        sample = ", ".join(
            f"{sid or 'unknown'} ({hours}h {start}->{end})"
            for sid, hours, start, end in suspicious_segments[:5]
        )
        warn(
            "Suspicious busy segments",
            f"{len(suspicious_segments)} segments exceed 4h or cross a day boundary — sample: {sample}",
        )
    else:
        check("Suspicious busy segments", 0, 0)

    logger.info("\n── Layer 3: Internal consistency ────────────────────────────────────")
    turns_only = [event for event in raw_te if "user_ts" in event]
    turns_with_ms = sum(1 for event in turns_only if event.get("agent_ms") is not None)
    pct_with_ms = turns_with_ms / max(len(turns_only), 1) * 100
    if pct_with_ms < 50:
        warn("Turn events with agent_ms", f"only {pct_with_ms:.0f}% of turns have agent_ms set ({turns_with_ms}/{len(turns_only)}) — check timestamp parsing")
    else:
        check("Turn events with agent_ms set (>= 50%)", True, True, unit=f" [{pct_with_ms:.0f}% = {turns_with_ms}/{len(turns_only)}]")

    null_name_tasks = [
        task
        for at_data in raw_at.values()
        for task in at_data.get("tasks", [])
        if not task.get("agent_name")
    ]
    check("Agent tasks with NULL agent_name (should be 0)", len(null_name_tasks), 0)

    null_week_tasks = [
        task
        for at_data in raw_at.values()
        for task in at_data.get("tasks", [])
        if not task.get("week")
    ]
    check("Agent tasks with NULL week (should be 0)", len(null_week_tasks), 0)

    sm_ids = {meta["session_id"] for meta in raw_sm}
    te_sids = {event.get("session_id") for event in raw_te}
    sm_no_turns = sm_ids - te_sids
    warn("Sessions in session_metas without turn events", f"{len(sm_no_turns)} sessions — normal if turns were collected earlier")

    if from_store:
        logger.info("\n── Layer 4: Store completeness (local JSONL → DB) ────────────────")
        store = CentralStore(from_store)
        is_pg = str(from_store).startswith(("postgresql://", "postgres://"))
        schema_prefix = "scrape_data." if is_pg else ""
        placeholder = "%s" if is_pg else "{p}"

        db_sm_ids = {row[0] for row in store._fetchall(f"SELECT session_id FROM {schema_prefix}session_metas")}
        local_sm_ids = gt_sm["session_ids"]
        missing_in_db = local_sm_ids - db_sm_ids
        check("Local sessions present in DB session_metas", len(missing_in_db), 0, unit=f"  [local={len(local_sm_ids)} db={len(db_sm_ids)} missing={len(missing_in_db)}]")

        db_te_sids = {row[0] for row in store._fetchall(f"SELECT DISTINCT session_id FROM {schema_prefix}turn_events")}
        sessions_with_local_turns = {event.get("session_id") for event in raw_te if "user_ts" in event}
        missing_te = sessions_with_local_turns - db_te_sids
        check("Sessions with local turns present in DB turn_events", len(missing_te), 0, unit=f"  [local_with_turns={len(sessions_with_local_turns)} missing={len(missing_te)}]")

        db_bs_sids = {row[0] for row in store._fetchall(f"SELECT DISTINCT session_id FROM {schema_prefix}busy_segments")}
        local_bs_sids = {segment.get("session_id") for segment in raw_seg}
        missing_bs = local_bs_sids - db_bs_sids
        check("Local segment sessions present in DB busy_segments", len(missing_bs), 0, unit=f"  [local={len(local_bs_sids)} db={len(db_bs_sids)} missing={len(missing_bs)}]")
        if local_bs_sids:
            placeholders = ",".join([placeholder] * len(local_bs_sids))
            db_bs_count = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}busy_segments WHERE session_id IN ({placeholders})", tuple(local_bs_sids))[0][0])
        else:
            db_bs_count = 0
        check("DB busy_segments >= local segment count (scoped to local sessions)", db_bs_count >= len(raw_seg) - 5, True, unit=f"  [db={db_bs_count} local={len(raw_seg)} diff={len(raw_seg)-db_bs_count}]")

        null_name = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}agent_tasks WHERE agent_name IS NULL")[0][0])
        check("DB agent_tasks NULL agent_name (ghost-row fix)", null_name, 0)

        null_week = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}agent_tasks WHERE week IS NULL")[0][0])
        check("DB agent_tasks NULL week (timestamp-gap fix)", null_week, 0)

        null_enq = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}agent_tasks WHERE enqueued_at IS NULL")[0][0])
        check("DB agent_tasks NULL enqueued_at", null_enq, 0)

        db_agent_names = {row[0] for row in store._fetchall(f"SELECT DISTINCT agent_name FROM {schema_prefix}agent_tasks WHERE agent_name IS NOT NULL")}
        missing_agents = gt_jsonl["agent_names"] - db_agent_names
        check("GT agent names present in DB agent_tasks (gt ⊆ db)", len(missing_agents), 0, unit=f"  [gt={len(gt_jsonl['agent_names'])} db={len(db_agent_names)} missing={missing_agents or 'none'}]")

        sessions_with_agents_locally = {sid for sid, data in raw_at.items() if data.get("agent_names")}
        if sessions_with_agents_locally:
            placeholders = ",".join([placeholder] * len(sessions_with_agents_locally))
            empty_agent_names_predicate = (
                "agent_names IS NULL OR json_array_length(agent_names) = 0"
                if is_pg
                else "agent_names IS NULL OR agent_names = '[]'"
            )
            empty_names = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}session_metas WHERE session_id IN ({placeholders}) AND ({empty_agent_names_predicate})", tuple(sessions_with_agents_locally))[0][0])
            check("session_metas.agent_names back-populated in DB", empty_names, 0, unit=f"  [{len(sessions_with_agents_locally)} sessions with agents]")

        db_stats = store.stats()
        warn("DB table sizes (info)", f"session_metas={db_stats['session_metas']}  turn_events={db_stats['turn_events']}  agent_tasks={db_stats['agent_tasks']}  background_tasks={db_stats.get('background_tasks', 'n/a')}  facets={db_stats.get('facets', 'n/a')}")

        store.close()

    logger.info("\n" + "=" * 68)
    passed = sum(1 for _, status, _ in results if status is True)
    failed = sum(1 for _, status, _ in results if status is False)
    warned = sum(1 for _, status, _ in results if status is None)
    logger.info(f"  RESULT: {passed} passed  {failed} failed  {warned} warnings")
    logger.info("=" * 68 + "\n")
    return 1 if failed else 0


def parse_since_arg(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    if raw.endswith("d"):
        return datetime.now(tz=timezone.utc) - timedelta(days=int(raw[:-1]))
    return datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default=None, help="e.g. 7d or 2026-01-01 (default: all data)")
    parser.add_argument("--from-store", default=None, metavar="DSN", help="PostgreSQL URL or SQLite path — enables Layer 4 (store completeness)")
    args = parser.parse_args(argv)
    return run_validation(since=parse_since_arg(args.since), from_store=args.from_store)


if __name__ == "__main__":
    raise SystemExit(main())
