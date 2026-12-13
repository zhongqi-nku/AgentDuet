"""Concurrency and fault-isolation tests."""

import asyncio
from pathlib import Path
import time

from agentduet.adapters import AdapterTimeoutError, MockAdapter
from agentduet.config import DuetConfig
from agentduet.core import SessionManager


def test_both_agents_execute_in_parallel(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "data")
    adapters = {
        "gemini": MockAdapter("gemini", delay_seconds=0.25),
        "codex": MockAdapter("codex", delay_seconds=0.25),
    }
    session = SessionManager(cfg, adapters)

    started = time.perf_counter()
    responses = asyncio.run(session.ask(["gemini", "codex"], "Parallel check"))
    elapsed = time.perf_counter() - started

    assert len(responses) == 2
    assert all(r.ok for r in responses)
    # Sequential execution would take >= 0.50s; concurrent should stay well below.
    assert elapsed < 0.45, f"Expected parallel execution, took {elapsed:.3f}s"


def test_single_agent_failure_does_not_block_peer(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "data")
    adapters = {
        "gemini": MockAdapter("gemini", delay_seconds=0.01),
        "codex": MockAdapter(
            "codex",
            delay_seconds=0.01,
            fail_with=AdapterTimeoutError("codex", "Timed out after 180.0s"),
        ),
    }
    session = SessionManager(cfg, adapters)

    responses = asyncio.run(session.ask(["gemini", "codex"], "Resilience check"))
    by_agent = {r.agent: r for r in responses}

    assert by_agent["gemini"].ok is True
    assert by_agent["gemini"].text != ""
    assert by_agent["codex"].ok is False
    assert "Timed out" in (by_agent["codex"].error or "")

    # Only the successful response (plus the user turn) is persisted into transcript.
    assert [t.speaker for t in session.context.turns] == ["user", "gemini"]
