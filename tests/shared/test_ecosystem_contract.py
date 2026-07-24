import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scrape_data.collectors import CollectorRegistry  # noqa: E402
from scrape_data.ecosystems.claude import ClaudeCollectorPipeline  # noqa: E402
from scrape_data.ecosystems.claude.sources import (  # noqa: E402
    agent_tasks,
    app_state,
    facets,
    plans,
    plugins,
    session_index,
    session_meta,
    sessions,
    settings,
)
from scrape_data.ecosystems.codex import CodexCollectorPipeline  # noqa: E402
from scrape_data.ecosystems.codex.sources import agent_tasks as codex_agent_tasks  # noqa: E402
from scrape_data.ecosystems.codex.sources import sessions as codex_sessions  # noqa: E402


def test_registry_holds_claude_and_codex_contracts():
    registry = CollectorRegistry()
    registry.register(
        ClaudeCollectorPipeline(
            session_index_module=session_index,
            session_meta_module=session_meta,
            sessions_module=sessions,
            facets_module=facets,
            app_state_module=app_state,
            plans_module=plans,
            plugins_module=plugins,
            settings_module=settings,
            agent_tasks_module=agent_tasks,
            cursor_path=Path("/tmp/claude-cursor.json"),
        )
    )
    registry.register(
        CodexCollectorPipeline(
            codex_sessions_module=codex_sessions,
            codex_agent_tasks_module=codex_agent_tasks,
            cursor_path=Path("/tmp/codex-cursor.json"),
        )
    )

    names = [pipeline.ecosystem for pipeline in registry.all()]
    assert names == ["claude", "codex"]
    for pipeline in registry.all():
        assert callable(pipeline.cursor_path)
        assert callable(pipeline.augment_developers)
        assert callable(pipeline.has_data)
        assert callable(pipeline.collect)
