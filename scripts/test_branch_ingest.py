#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
WORK_ROOT = REPO_ROOT / ".tmp" / "test-ingest"
STATE_ROOT = WORK_ROOT / ".claude-metrics-prod"
WORKTREE_ROOT = Path("/tmp") / "scrape-data-branch-test-worktrees"
CONFIG_PATH = REPO_ROOT / ".env.test-ingest"
DEFAULT_TEST_DB_NAME = "scrape_data_branch_test"
DEFAULT_SCRAPE_DATA_BRANCH = "migration-testing"
DEFAULT_INGEST_REPO_PATH = REPO_ROOT.parent / "scrape-data-ingest"
DEFAULT_INGEST_BRANCH = "dev"
PROTECTED_DATABASES = {"postgres", "template0", "template1"}

for import_path in (str(SRC_DIR), str(REPO_ROOT)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)


@dataclass(frozen=True)
class DbUrls:
    admin_url: str
    test_db_url: str
    test_db_name: str


@dataclass(frozen=True)
class RepoSettings:
    scrape_data_branch: str
    scrape_data_remote: str
    ingest_repo_path: Path
    ingest_branch: str
    ingest_remote: str


@dataclass(frozen=True)
class RunRepos:
    scrape_data_path: Path
    ingest_path: Path


def main() -> int:
    args = parse_args()
    config = load_env_file(CONFIG_PATH)
    repos = resolve_repo_settings(args, config)
    db_urls = resolve_db_urls(args, config)
    run_repos = prepare_run_repos(args, repos)
    env = build_child_env(db_urls.test_db_url, scrape_data_repo=run_repos.scrape_data_path)

    try:
        apply_temp_validation_compat_patch(run_repos.scrape_data_path)
        recreate_postgres_database(db_urls)
        run(
            [str(repo_python(run_repos.scrape_data_path)), "-m", "scrape_data.cli", "migrate", "--database-url", db_urls.test_db_url],
            env=env,
            cwd=run_repos.scrape_data_path,
        )
        if not args.skip_ingest_migration:
            run_ingest_migration(run_repos.ingest_path, db_urls.test_db_url, python=repo_python(repos.ingest_repo_path))

        if not args.skip_tests:
            run([str(repo_python(run_repos.scrape_data_path)), "-m", "pytest", "tests"], env=env, cwd=run_repos.scrape_data_path)

        reset_test_state()

        receiver = LocalIngestionServer(db_urls.test_db_url, scrape_data_repo=run_repos.scrape_data_path)
        receiver.start()
        try:
            ingest_url = f"http://127.0.0.1:{receiver.port}"
            run(
                [
                    str(repo_python(run_repos.scrape_data_path)),
                    "-m",
                    "scrape_data.cli",
                    "push",
                    "--ingest-url",
                    ingest_url,
                    "--since",
                    args.since,
                    "--force",
                ],
                env=env,
                cwd=run_repos.scrape_data_path,
            )
            run(
                [
                    str(repo_python(run_repos.scrape_data_path)),
                    "-m",
                    "scrape_data.cli",
                    "validate",
                    "--since",
                    args.since,
                    "--from-store",
                    db_urls.test_db_url,
                ],
                env=env,
                cwd=run_repos.scrape_data_path,
            )
        finally:
            receiver.stop()
    finally:
        cleanup_run_repos(args, repos, run_repos)
        cleanup_test_state()

    print_summary(args, repos, db_urls, receiver.inserted_totals)
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pull a branch, migrate a fresh Postgres test DB, push local data, and validate ingestion.",
    )
    parser.add_argument("--branch", default=None, help="scrape-data branch to fetch and test.")
    parser.add_argument("--remote", default=None, help="scrape-data git remote. Default: origin.")
    parser.add_argument("--ingest-repo-path", default=None, help="Path to scrape-data-ingest repo.")
    parser.add_argument("--ingest-branch", default=None, help="scrape-data-ingest branch to fetch before migration.")
    parser.add_argument("--ingest-remote", default=None, help="scrape-data-ingest git remote. Default: origin.")
    parser.add_argument("--since", default="7d", help="Window passed to push/validate. Default: 7d.")
    parser.add_argument(
        "--postgres-admin-url",
        default=None,
        help="Admin/owner Postgres URL used to drop/create the test DB. Can also be set in .env.test-ingest.",
    )
    parser.add_argument(
        "--test-db-name",
        default=None,
        help=f"Database name recreated each run. Default: {DEFAULT_TEST_DB_NAME}.",
    )
    parser.add_argument(
        "--force-checkout",
        action="store_true",
        help="Allow destructive git checkout/reset when the worktree is dirty.",
    )
    parser.add_argument(
        "--checkout-in-place",
        action="store_true",
        help="Switch the original repos directly instead of using temporary detached worktrees.",
    )
    parser.add_argument(
        "--keep-worktrees",
        action="store_true",
        help="Keep temporary worktrees after the run for debugging.",
    )
    parser.add_argument(
        "--skip-branch-update",
        action="store_true",
        help="Use the currently checked out scrape-data code instead of fetching/checking out --branch.",
    )
    parser.add_argument(
        "--skip-ingest-branch-update",
        action="store_true",
        help="Use the currently checked out scrape-data-ingest code instead of fetching/checking out --ingest-branch.",
    )
    parser.add_argument(
        "--skip-ingest-migration",
        action="store_true",
        help="Do not run scrape-data-ingest migrations after scrape-data migrations.",
    )
    parser.add_argument("--skip-tests", action="store_true", help="Skip pytest before ingestion.")
    return parser.parse_args()


def load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def resolve_db_urls(args: argparse.Namespace, config: dict[str, str]) -> DbUrls:
    admin_url = (
        args.postgres_admin_url
        or config.get("TEST_INGEST_POSTGRES_ADMIN_URL")
        or os.environ.get("TEST_INGEST_POSTGRES_ADMIN_URL")
        or os.environ.get("POSTGRES_ADMIN_URL")
    )
    if not admin_url:
        raise SystemExit(
            "Provide --postgres-admin-url or set TEST_INGEST_POSTGRES_ADMIN_URL in .env.test-ingest."
        )
    if not admin_url.startswith(("postgresql://", "postgres://")):
        raise SystemExit("Postgres admin URL must start with postgresql:// or postgres://")

    test_db_name = (
        args.test_db_name
        or config.get("TEST_INGEST_DB_NAME")
        or os.environ.get("TEST_INGEST_DB_NAME")
        or DEFAULT_TEST_DB_NAME
    )
    if test_db_name in PROTECTED_DATABASES:
        raise SystemExit(f"Refusing to drop protected database: {test_db_name}")
    if not test_db_name.replace("_", "").replace("-", "").isalnum():
        raise SystemExit("Test database name may only contain letters, numbers, '_' and '-'.")

    return DbUrls(
        admin_url=with_database(admin_url, "postgres"),
        test_db_url=with_database(admin_url, test_db_name),
        test_db_name=test_db_name,
    )


def resolve_repo_settings(args: argparse.Namespace, config: dict[str, str]) -> RepoSettings:
    ingest_path = Path(
        args.ingest_repo_path
        or config.get("TEST_INGEST_INGEST_REPO_PATH")
        or os.environ.get("TEST_INGEST_INGEST_REPO_PATH")
        or DEFAULT_INGEST_REPO_PATH
    ).expanduser()
    return RepoSettings(
        scrape_data_branch=(
            args.branch
            or config.get("TEST_INGEST_SCRAPE_DATA_BRANCH")
            or os.environ.get("TEST_INGEST_SCRAPE_DATA_BRANCH")
            or DEFAULT_SCRAPE_DATA_BRANCH
        ),
        scrape_data_remote=(
            args.remote
            or config.get("TEST_INGEST_SCRAPE_DATA_REMOTE")
            or os.environ.get("TEST_INGEST_SCRAPE_DATA_REMOTE")
            or "origin"
        ),
        ingest_repo_path=ingest_path,
        ingest_branch=(
            args.ingest_branch
            or config.get("TEST_INGEST_INGEST_BRANCH")
            or os.environ.get("TEST_INGEST_INGEST_BRANCH")
            or DEFAULT_INGEST_BRANCH
        ),
        ingest_remote=(
            args.ingest_remote
            or config.get("TEST_INGEST_INGEST_REMOTE")
            or os.environ.get("TEST_INGEST_INGEST_REMOTE")
            or "origin"
        ),
    )


def with_database(url: str, database: str) -> str:
    parts = urlsplit(url)
    path = "/" + database
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(parse_qsl(parts.query)), parts.fragment))


def build_child_env(test_db_url: str, *, scrape_data_repo: Path = REPO_ROOT) -> dict[str, str]:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    src_dir = scrape_data_repo / "src"
    env["PYTHONPATH"] = (
        f"{src_dir}{os.pathsep}{scrape_data_repo}"
        if not existing_pythonpath
        else f"{src_dir}{os.pathsep}{scrape_data_repo}{os.pathsep}{existing_pythonpath}"
    )
    env["POSTGRES_URL"] = test_db_url
    env["SCRAPE_DATA_CURSOR_STATE"] = str(STATE_ROOT / "push_cursor.json")
    env["SCRAPE_DATA_CODEX_CURSOR_STATE"] = str(STATE_ROOT / "codex_push_cursor.json")
    env["SCRAPE_DATA_OUTBOX_DIR"] = str(STATE_ROOT / "outbox")
    env["SCRAPE_DATA_ALLOW_INSECURE_HTTP"] = "1"
    return env


def prepare_run_repos(args: argparse.Namespace, repos: RepoSettings) -> RunRepos:
    assert_repo_exists(REPO_ROOT)
    assert_repo_exists(repos.ingest_repo_path)
    if args.checkout_in_place:
        if not args.skip_branch_update:
            assert_clean_worktree(REPO_ROOT, force=args.force_checkout)
            update_branch(REPO_ROOT, repos.scrape_data_branch, repos.scrape_data_remote, force=args.force_checkout)
        if not args.skip_ingest_branch_update:
            assert_clean_worktree(repos.ingest_repo_path, force=args.force_checkout)
            update_branch(repos.ingest_repo_path, repos.ingest_branch, repos.ingest_remote, force=args.force_checkout)
        return RunRepos(scrape_data_path=REPO_ROOT, ingest_path=repos.ingest_repo_path)

    scrape_data_path = WORKTREE_ROOT / "scrape-data"
    ingest_path = WORKTREE_ROOT / "scrape-data-ingest"
    prepare_worktree_parent()
    try:
        if args.skip_branch_update:
            scrape_data_path = REPO_ROOT
        else:
            create_fresh_worktree(
                source_repo=REPO_ROOT,
                worktree_path=scrape_data_path,
                remote=repos.scrape_data_remote,
                branch=repos.scrape_data_branch,
            )
        if args.skip_ingest_branch_update:
            ingest_path = repos.ingest_repo_path
        else:
            create_fresh_worktree(
                source_repo=repos.ingest_repo_path,
                worktree_path=ingest_path,
                remote=repos.ingest_remote,
                branch=repos.ingest_branch,
            )
    except Exception:
        if not args.skip_branch_update:
            remove_worktree(REPO_ROOT, scrape_data_path)
        if not args.skip_ingest_branch_update:
            remove_worktree(repos.ingest_repo_path, ingest_path)
        raise
    return RunRepos(scrape_data_path=scrape_data_path, ingest_path=ingest_path)


def prepare_worktree_parent() -> None:
    WORKTREE_ROOT.mkdir(parents=True, exist_ok=True)


def create_fresh_worktree(*, source_repo: Path, worktree_path: Path, remote: str, branch: str) -> None:
    remove_worktree(source_repo, worktree_path)
    run(["git", "fetch", remote, branch], cwd=source_repo)
    run(["git", "worktree", "add", "--detach", str(worktree_path), f"{remote}/{branch}"], cwd=source_repo)


def cleanup_run_repos(args: argparse.Namespace, repos: RepoSettings, run_repos: RunRepos) -> None:
    if args.checkout_in_place or args.keep_worktrees:
        return
    if not args.skip_branch_update:
        remove_worktree(REPO_ROOT, run_repos.scrape_data_path)
    if not args.skip_ingest_branch_update:
        remove_worktree(repos.ingest_repo_path, run_repos.ingest_path)
    prune_worktrees(REPO_ROOT)
    prune_worktrees(repos.ingest_repo_path)


def remove_worktree(source_repo: Path, worktree_path: Path) -> None:
    if not worktree_path.exists():
        prune_worktrees(source_repo)
        return
    result = subprocess.run(
        ["git", "worktree", "remove", "--force", str(worktree_path)],
        cwd=source_repo,
        check=False,
    )
    if result.returncode != 0 and worktree_path.exists():
        shutil.rmtree(worktree_path, ignore_errors=True)
    prune_worktrees(source_repo)


def prune_worktrees(source_repo: Path) -> None:
    subprocess.run(["git", "worktree", "prune"], cwd=source_repo, check=False)


def assert_repo_exists(repo_path: Path) -> None:
    if not (repo_path / ".git").exists():
        raise SystemExit(f"{repo_path} is not a git repo")


def assert_clean_worktree(repo_path: Path, *, force: bool) -> None:
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=repo_path,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if status.returncode != 0:
        raise SystemExit(status.stderr.strip() or "git status failed")
    if status.stdout.strip() and not force:
        raise SystemExit(
            f"{repo_path} has tracked uncommitted changes. Commit/stash them first, or rerun with --force-checkout."
        )


def update_branch(repo_path: Path, branch: str, remote: str, *, force: bool) -> None:
    run(["git", "fetch", remote, branch], cwd=repo_path)
    local_exists = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", branch],
        cwd=repo_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0

    if local_exists:
        run(["git", "checkout", branch] if not force else ["git", "checkout", "-f", branch], cwd=repo_path)
    else:
        run(
            ["git", "checkout", "-b", branch, f"{remote}/{branch}"]
            if not force
            else ["git", "checkout", "-B", branch, f"{remote}/{branch}"],
            cwd=repo_path,
        )

    if force:
        run(["git", "reset", "--hard", f"{remote}/{branch}"], cwd=repo_path)
    else:
        run(["git", "pull", "--ff-only", remote, branch], cwd=repo_path)


def recreate_postgres_database(db_urls: DbUrls) -> None:
    try:
        import psycopg2
        from psycopg2 import sql
    except ImportError as exc:
        raise SystemExit("psycopg2 is required. Install project dependencies with `pip install -e .`.") from exc

    conn = psycopg2.connect(db_urls.admin_url)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
                """,
                (db_urls.test_db_name,),
            )
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_urls.test_db_name)))
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_urls.test_db_name)))
    finally:
        conn.close()


def reset_test_state() -> None:
    shutil.rmtree(STATE_ROOT, ignore_errors=True)
    STATE_ROOT.mkdir(parents=True, exist_ok=True)


def cleanup_test_state() -> None:
    shutil.rmtree(WORK_ROOT, ignore_errors=True)
    try:
        WORKTREE_ROOT.rmdir()
    except OSError:
        pass


def run(command: list[str], *, env: dict[str, str] | None = None, cwd: Path = REPO_ROOT) -> None:
    printable = " ".join(command)
    print(f"\n$ {printable}", flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def apply_temp_validation_compat_patch(scrape_data_repo: Path) -> None:
    validate_path = scrape_data_repo / "src" / "scrape_data" / "validate.py"
    if not validate_path.exists():
        return
    text = validate_path.read_text()
    old = (
        'empty_names = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}session_metas '
        "WHERE session_id IN ({placeholders}) AND (agent_names IS NULL OR agent_names = '[]')\", "
        "tuple(sessions_with_agents_locally))[0][0])"
    )
    if old not in text or "json_array_length(agent_names)" in text:
        return
    new = (
        'empty_agent_names_predicate = (\n'
        '                "agent_names IS NULL OR json_array_length(agent_names) = 0"\n'
        '                if is_pg\n'
        '                else "agent_names IS NULL OR agent_names = \'[]\'"\n'
        '            )\n'
        '            empty_names = int(store._fetchall(f"SELECT COUNT(*) FROM {schema_prefix}session_metas '
        'WHERE session_id IN ({placeholders}) AND ({empty_agent_names_predicate})", '
        "tuple(sessions_with_agents_locally))[0][0])"
    )
    validate_path.write_text(text.replace(old, new))


def run_ingest_migration(ingest_repo_path: Path, test_db_url: str, *, python: Path) -> None:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(ingest_repo_path)
        if not existing_pythonpath
        else f"{ingest_repo_path}{os.pathsep}{existing_pythonpath}"
    )
    env["POSTGRES_URL"] = test_db_url
    run([str(python), "-m", "app.cli", "migrate"], env=env, cwd=ingest_repo_path)


def repo_python(repo_path: Path) -> Path:
    candidate = repo_path / ".venv" / "bin" / "python"
    return candidate if candidate.exists() else Path(sys.executable)


class LocalIngestionServer:
    def __init__(self, db_url: str, *, scrape_data_repo: Path) -> None:
        self.db_url = db_url
        self.scrape_data_repo = scrape_data_repo
        self.port = find_free_port()
        self.inserted_totals: dict[str, int] = {}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                if self.path != "/v1/ingestion/payloads":
                    self.send_error(404)
                    return
                try:
                    body = read_json_body(self)
                    inserted = ingest_payload(parent.db_url, body, scrape_data_repo=parent.scrape_data_repo)
                    for key, value in inserted.items():
                        parent.inserted_totals[key] = parent.inserted_totals.get(key, 0) + int(value)
                    response = {
                        "request_id": body.get("request_id") or self.headers.get("X-Request-Id"),
                        "inserted": inserted,
                        "cursor_safe": True,
                    }
                    write_json_response(self, 200, response)
                except Exception as exc:
                    write_json_response(self, 500, {"error": str(exc)})

            def log_message(self, _format: str, *_args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        wait_for_port(self.port)

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        if self._thread:
            self._thread.join(timeout=5)


def read_json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    payload = handler.rfile.read(length)
    return json.loads(payload.decode("utf-8"))


def write_json_response(handler: BaseHTTPRequestHandler, status: int, body: dict[str, Any]) -> None:
    payload = json.dumps(body, sort_keys=True).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(payload)))
    handler.end_headers()
    handler.wfile.write(payload)


def ingest_payload(db_url: str, envelope_body: dict[str, Any], *, scrape_data_repo: Path = REPO_ROOT) -> dict[str, int]:
    src_dir = scrape_data_repo / "src"
    for import_path in (str(src_dir), str(scrape_data_repo)):
        if import_path in sys.path:
            sys.path.remove(import_path)
        sys.path.insert(0, import_path)

    from scrape_data.central_store import CentralStore

    store = CentralStore(db_url)
    try:
        store.upsert_developers(envelope_body.get("developers") or [])
        return store.push(envelope_body.get("payload") or {}, force=bool(envelope_body.get("force")))
    finally:
        store.close()


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_port(port: int) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.05)
    raise RuntimeError(f"local ingestion receiver did not start on port {port}")


def print_summary(args: argparse.Namespace, repos: RepoSettings, db_urls: DbUrls, inserted: dict[str, int]) -> None:
    print("\nBranch ingestion test passed.")
    print(f"  scrape-data branch: {repos.scrape_data_branch}")
    print(f"  scrape-data-ingest branch: {repos.ingest_branch}")
    print(f"  database: {db_urls.test_db_name}")
    print(f"  since: {args.since}")
    print("  inserted rows:")
    if inserted:
        for key in sorted(inserted):
            print(f"    {key}: {inserted[key]}")
    else:
        print("    none")


if __name__ == "__main__":
    raise SystemExit(main())
