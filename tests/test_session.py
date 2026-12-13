"""Session persistence, resume, fork, and export tests."""

import asyncio
from pathlib import Path

from agentduet.adapters import MockAdapter
from agentduet.config import DuetConfig
from agentduet.core import SessionManager


def test_session_save_resume_fork_and_export(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "data")
    adapters_a = {
        "gemini": MockAdapter("gemini", delay_seconds=0.0),
        "codex": MockAdapter("codex", delay_seconds=0.0),
    }
    session_a = SessionManager(cfg, adapters_a, session_id="sess-001", title="Research")
    resps = asyncio.run(session_a.ask(["gemini", "codex"], "Initial question"))
    assert len(resps) == 2
    assert all(r.ok for r in resps)

    # Resume in a brand-new SessionManager instance.
    adapters_b = {
        "gemini": MockAdapter("gemini", delay_seconds=0.0),
        "codex": MockAdapter("codex", delay_seconds=0.0),
    }
    session_b = SessionManager(cfg, adapters_b)
    record = session_b.resume("sess-001")
    assert record.session_id == "sess-001"
    assert len(session_b.context.turns) == 3  # 1 user + 2 agent replies
    assert adapters_b["gemini"].native_session_id is not None
    assert adapters_b["codex"].native_session_id is not None

    # Fork creates a new session ID and resets external native bindings.
    fork_id = session_b.fork("Branch B")
    assert fork_id != "sess-001"
    assert adapters_b["gemini"].native_session_id is None
    assert len(session_b.list_sessions()) == 2

    # Export to Markdown.
    md_path = session_b.export_markdown(tmp_path / "exports" / "transcript.md")
    content = md_path.read_text(encoding="utf-8")
    assert "Branch B" in content
    assert "Initial question" in content
