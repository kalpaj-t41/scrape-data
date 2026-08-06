# scrape_data

Offline collector pipeline that reads raw `.claude*` / `.codex*` directory files produced by
Claude Code and Codex CLI, writes normalized payloads to a local outbox, and sends them to a
remote ingestion API over HTTPS.

Collection only — no metric computation. No Claude hooks or plugins required; reads files these
tools already write.

---

## Architecture

```
Per-machine                                  Remote ingest API                   Central store
────────────                                 ─────────────────                   ─────────────
src/scrape_data/
  collectors/          core registry, discover, state, services
  ecosystems/
    claude/sources/     sessions, session_index, session_meta,
                         agent_tasks, facets, app_state, plans, ...
    codex/sources/       sessions
  push.py               composition root (PushService)      ──▶  HTTPS ingest server ──▶ Postgres
  cli.py                `scrape-data push|migrate|validate`
```

**Session source of truth = JSONL.** `session_index.py` reconstructs session records from
`projects/**/*.jsonl` (always present); `session_meta.py` telemetry only fills gaps. See
`docs/jsonl-session-index-plan.md`.

---

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Python 3.11+ required.

Schema is managed by alembic, not by the app at runtime — run this once against a fresh database
before pushing to it:

```bash
scrape-data migrate --database-url sqlite:///central.db
# or
scrape-data migrate --database-url postgresql://user:pass@host:5432/db
```

---

## Usage

**Push local data to the ingestion API:**

```bash
export SCRAPE_DATA_INGEST_URL=https://ingest.example.com
export SCRAPE_DATA_INGEST_SHARED_SECRET=<shared-secret>
scrape-data push --since 7d
```

Or via the onboarding scripts (bootstrap a venv, install, and run in one step):

```bash
./push.sh --since 7d          # Linux/macOS
.\push.ps1 --since 7d         # Windows
```

`--force` is forwarded to the ingestion API. Local cursor files are updated only after the API
confirms success.

---

## Options

### `scrape-data push`

| Flag | Default | Description |
|---|---|---|
| `--ingest-url` | `SCRAPE_DATA_INGEST_URL` env | HTTPS base URL of the remote ingestion API |
| `--since` | `7d` | Collect sessions modified within this window |
| `--force` | off | Re-push all data in scope (scoped delete + reinsert) |
| `--dry-run` | off | Show the normalized payload without creating outbox files or writing remotely |

### `scrape-data migrate`

| Flag | Default | Description |
|---|---|---|
| `--database-url` | `POSTGRES_URL` env | SQLite or PostgreSQL URL to run alembic migrations against |
| `--revision` | `head` | Target alembic revision |

### `scrape-data validate`

```bash
scrape-data validate                  # local data only
scrape-data validate --since 30d      # restrict window
scrape-data validate --from-store <db-url-or-path>  # also check store completeness
```

Legacy validation script usage still works:

```bash
python3 validate.py                  # local data only
python3 validate.py --since 30d      # restrict window
python3 validate.py --from-store <db-url-or-path>  # also check store completeness
```

Independently recomputes ground truth from raw JSONL / session-meta files and compares it against
what the collector layer produces — catches silent drift/bugs in collection, not a business
feature.

---

## Data sources (read-only)

| Path | Role |
|---|---|
| `~/.claude*/projects/**/*.jsonl` | **Source of truth** — transcripts: turns, tool_use, structuredPatch (lines), usage (tokens), permissionMode, sidechain, queue-operation. `subagents/` files are not sessions. |
| `~/.claude*/usage-data/session-meta/*.json` | Optional telemetry — enrichment / orphan fallback only (large coverage gaps) |
| `~/.claude*/usage-data/facets/*.json` | AI-analysed outcomes — goal, achievement, friction |
| `~/.claude*/.claude.json` | App state — startup count, background task flag |
| `~/.claude*/plans/*.md` | Plan files — plan-mode fallback signal |
| `~/.codex*/sessions/**/*.jsonl` | Codex CLI transcripts |

---

## Local outbox

Before sending, `scrape-data push` writes each payload to a local outbox under
`~/.claude-metrics-prod/outbox/`.

- `pending/` contains payloads not yet acknowledged by the server
- `sent/` contains payloads already accepted by the server

Pending payloads are retried on the next `scrape-data push` run before cursor state is advanced.

---

## PostgreSQL schema (`scrape_data`)

| Table | Rows | Key columns |
|---|---|---|
| `session_metas` | one per session | `start_time`, `duration_minutes`, `tool_counts`, `agent_names`, `source` |
| `turn_events` | one per turn | `user_ts`, `agent_ms`, `is_sidechain`, `permission_mode`, `tool_uses` |
| `facets` | one per session | `outcome`, `session_type`, `claude_helpfulness`, `goal_categories` |
| `app_state` | one per developer | `total_startups`, `has_used_background_task` |
| `plans` | one per developer | `total_plans`, `new_plans_since_last_run` |
| `agent_tasks` | one per agent invocation | `agent_name`, `task_description`, `status`, `enqueued_at` |
| `background_tasks` | one per agent-less enqueue | `session_id`, `enqueued_at`, `week` |
| `busy_segments` | many per session | `start_ts`, `end_ts`, `is_sidechain` |
| `developers` | one per developer | `name`, `email`, `claude_dirs` |

SQLite mirrors these tables. Schema is created/evolved exclusively via alembic
(`alembic/versions/`) — `central_store.py` assumes the schema already exists and raises a clear
error if it doesn't.

---

## Directory layout

```
scrape_data/
  src/scrape_data/
    collectors/          core, ecosystem-agnostic library code
      registry.py         CollectorRegistry — pipelines register by ecosystem
      adapter.py           CollectorAdapter — fans out collect/augment across pipelines
      discover.py          finds all ~/.claude*/~/.codex* dirs, maps to developer keys
      state.py             CursorStateStore — persisted per-session prompt cursors
      utils.py             parse_iso, select_sessions_for_push, filter_turn_events
      models/              DeveloperIdentity, CollectedPayload, CursorState
      repos/                CentralStoreRepository (thin wrapper over central_store)
      services/             PushService, ValidationService, PrivacyService
    ecosystems/
      claude/               pipeline + sources (sessions, session_index, session_meta,
                             agent_tasks, facets, app_state, plans, plugins, settings)
      codex/                pipeline + sources (sessions)
    central_store.py       SQLite / PostgreSQL dual backend (schema owned by alembic)
    push.py                composition root — build_registry(), push() (PushService wiring)
    migrate.py             alembic upgrade_database() wrapper
    cli.py                 `scrape-data push|migrate|validate` console entrypoint
  alembic/                versioned schema migrations
  central_store.py         root shim → scrape_data.central_store (back-compat)
  push.py                  root shim → scrape_data.push / scrape_data.cli (back-compat, deprecated)
  push.sh / push.ps1       onboarding scripts: bootstrap venv, pip install -e ., run scrape-data push
  validate.py              collector accuracy + store completeness checks
  docs/                    jsonl-session-index-plan.md (see CLAUDE.md)
```
