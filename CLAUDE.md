# scrape_data — Claude Code Context

## What this project is

A data collection layer that reads raw `.claude*` (Claude Code) and `.codex*` (Codex CLI)
directory files produced across a developer's machine, normalizes them, and pushes structured
session data to a central store (SQLite or PostgreSQL).

No Claude hooks. No plugin. Pure offline batch collection of files these tools already write.
**No metric computation** — this repo is collectors + central store only. Computing AI-nativeness
metrics from the collected data is explicitly out of scope; it lived in a `computers/` registry
that has been removed.

**Status: built and running.** Collectors (Claude + Codex ecosystems), the collector registry,
both store backends (SQLite + PostgreSQL), push, and alembic-managed schema are implemented.

## Key design decisions

- **JSONL is the source of truth**: `projects/**/*.jsonl` transcripts are always written by
  Claude Code, so per-session data is reconstructed from them
  (`src/scrape_data/ecosystems/claude/sources/session_index.py`). `usage-data/session-meta/*.json`
  is optional telemetry (often absent — one account here has none) and is used only as enrichment
  / for orphan sessions. See `docs/jsonl-session-index-plan.md`.
- **Multi-ecosystem, multi-account aware**: scans all `~/.claude*` and `~/.codex*` directories, not
  just the default one.
- **No instrumentation required**: reads files these tools write natively.
- **Incremental**: tracks last-processed timestamp / pushed session-ids per session
  (`~/.claude-metrics-prod-final/push_cursor.json`, `codex_push_cursor.json`) to avoid re-parsing/re-pushing
  unchanged sessions.
- **Identity merging**: same developer may have work + personal accounts — merged by git email hash.
- **Schema owned by alembic**: `alembic/versions/` is the only place schema is created or evolved;
  `central_store.py` assumes the schema already exists and raises a clear error if it doesn't.
- **One run mode**: per-machine collect → push to a central store. There is no compute/report mode.

## Directory layout

```
scrape_data/
  docs/
    jsonl-session-index-plan.md         ← plan (JSONL-primary sessions) — IMPLEMENTED
  src/scrape_data/
    collectors/           core, ecosystem-agnostic library code
      registry.py            CollectorRegistry — pipelines register by ecosystem
      adapter.py              CollectorAdapter — fans out collect/augment across pipelines
      discover.py              build developer_map (identity merge)
      state.py                 CursorStateStore — persisted per-session prompt cursors
      utils.py                 parse_iso, select_sessions_for_push, filter_turn_events
      models/                  DeveloperIdentity, CollectedPayload, CursorState
      repos/                   CentralStoreRepository (thin wrapper over central_store)
      services/                PushService, ValidationService, PrivacyService
    ecosystems/
      claude/                  pipeline + sources: sessions, session_index, session_meta,
                                agent_tasks, facets, app_state, plans, plugins, settings
      codex/                   pipeline + sources: sessions
    central_store.py        SQLite + PostgreSQL backends (push / pull_raw / stats)
    push.py                 composition root — build_registry(), push() (PushService wiring)
    migrate.py               alembic upgrade_database() wrapper
    cli.py                   `scrape-data push|migrate|validate` console entrypoint
  alembic/                 versioned schema migrations (source of truth for DDL)
  central_store.py          root shim → scrape_data.central_store (back-compat)
  push.py                   root shim → scrape_data.push / scrape_data.cli (deprecated, back-compat)
  push.sh / push.ps1        onboarding scripts: bootstrap venv, pip install -e ., run scrape-data push
  validate.py               collector accuracy + store completeness checks
```

## Data sources (read-only)

| File/Dir | Role |
|---|---|
| `~/.claude*/projects/**/*.jsonl` | **Source of truth** — transcripts; timestamps, tool_use, structuredPatch (lines), usage (tokens), permissionMode, sidechain, queue-operation. Sub-agent transcripts live under `subagents/` and are NOT sessions. |
| `~/.claude*/usage-data/session-meta/*.json` | Optional telemetry — enrichment / orphan fallback only |
| `~/.claude*/usage-data/facets/*.json` | AI-analyzed outcomes — goal, achievement, friction |
| `~/.claude*/.claude.json` | App state — numStartups, hasUsedBackgroundTask, flags |
| `~/.claude*/plans/*.md` | Saved plan files |
| `~/.claude*/plugins/installed_plugins.json` | Installed plugins per account |
| `~/.claude*/settings.json` | Hooks and permission configuration |
| `~/.codex*/sessions/**/*.jsonl` | Codex CLI transcripts |

## Running

```bash
# One-time, per database:
scrape-data migrate --database-url sqlite:///central.db

# Per machine: collect local ~/.claude*/~/.codex* files, push to the central store
scrape-data push --central <sqlite-path|postgres-url> --since 7d     # add --force to refresh

# Or via the onboarding scripts (bootstrap venv + install + run):
./push.sh --since 7d          # Linux/macOS
.\push.ps1 --since 7d         # Windows
```

`--force` on push is a **scoped** refresh: it deletes + reinserts only the session_ids in the
current payload (this machine's sessions within `--since`); other developers' sessions are untouched.

## Key terms

- **Busy segments**: raw start/end timestamp spans per session/sub-agent, collected from JSONL into
  the `busy_segments` table — the raw data any downstream agent-hours computation would use. This
  repo collects the segments; it does not compute agent-hours metrics from them.
- **Parallel agents / sidechains**: concurrent sub-agent sessions (`agent_colors_in_session`,
  `is_sidechain`, overlapping windows) — collected, not scored.
- **Skill**: slash commands invoked during sessions (`/deep-research`, `/code-review`, etc.) —
  collected as `turn_events` rows with `event_type='skill'`.
- **Agent tasks / background tasks**: sub-agent delegation and `queue-operation` enqueues, captured
  by `agent_tasks.py` into the `agent_tasks`/`background_tasks` tables.
- **Source of truth**: JSONL-derived `session_index` records; `source` field on `session_metas` =
  `jsonl` | `telemetry` | `codex`.
