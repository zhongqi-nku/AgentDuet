"""Tests verifying KV/Prompt Cache optimizations across Context, Autonomous, and Adapters."""

import asyncio
from pathlib import Path
import stat
import sys

from agentduet.adapters import AntigravityAdapter, CodexAdapter, MockAdapter
from agentduet.config import DuetConfig
from agentduet.core import AutonomousDialogueEngine, ContextManager, SessionManager


def _write_exec(path: Path, body: str) -> str:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_stateless_context_maintains_append_only_prefix_stability():
    """Without native sessions, shared history must stay strictly append-only between compactions."""
    ctx = ContextManager(agent_roles={"gemini": "Role A"}, max_shared_turns=10)
    for i in range(1, 6):
        ctx.add_turn("user", f"Question {i}")
        ctx.add_turn("gemini", f"Answer {i}")

    p1 = ctx.build_prompt("gemini", "Next Q")
    prefix1 = p1.split("[Current Message For GEMINI]")[0].rstrip()

    # Add two more turns (still below chunked compaction threshold 2 * max_shared_turns).
    ctx.add_turn("user", "Question 6")
    ctx.add_turn("gemini", "Answer 6")
    p2 = ctx.build_prompt("gemini", "Next Q 2")
    prefix2 = p2.split("[Current Message For GEMINI]")[0].rstrip()

    # Exact prefix match guarantees KV cache hits!
    assert prefix2.startswith(prefix1)


def test_autonomous_dialogue_sends_schema_once_and_uses_blackboard_delta(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "data")
    gemini = MockAdapter("gemini", delay_seconds=0.0)
    codex = MockAdapter("codex", delay_seconds=0.0)
    session = SessionManager(cfg, {"gemini": gemini, "codex": codex})

    report = asyncio.run(
        AutonomousDialogueEngine(session).run(
            "Optimize KV cache utilization", max_turns=6, mode="unattended"
        )
    )
    assert report.stop_reason == "converged"
    assert len(gemini.received_prompts) == 2
    assert len(codex.received_prompts) == 2

    # Turn 1 (cold prefix): contains full blackboard and schema instructions.
    assert "### Shared Blackboard" in gemini.received_prompts[0]
    assert "At the very end of your response" in gemini.received_prompts[0]

    # Turn 2 (warm native session): uses compact Blackboard Delta and does NOT repeat schema!
    assert "### Blackboard Delta" in gemini.received_prompts[1]
    assert "At the very end of your response" not in gemini.received_prompts[1]
    assert "### Blackboard Delta" in codex.received_prompts[1]
    assert "At the very end of your response" not in codex.received_prompts[1]


def test_adapters_parse_cached_token_usage(tmp_path: Path):
    agy_cli = _write_exec(
        tmp_path / "agy_usage.py",
        """
import json
print(json.dumps({
    "conversation_id": "agy-c1",
    "response": "ok",
    "usageMetadata": {"promptTokenCount": 1000, "cachedContentTokenCount": 800, "candidatesTokenCount": 120}
}))
""",
    )
    agy = AntigravityAdapter(command=agy_cli, timeout_seconds=5.0)
    r_agy = asyncio.run(agy.send_message("hi"))
    assert r_agy.input_tokens == 1000
    assert r_agy.cached_input_tokens == 800
    assert r_agy.output_tokens == 120
    assert r_agy.cache_hit_rate == 0.8

    codex_cli = _write_exec(
        tmp_path / "codex_usage.py",
        """
import json
print(json.dumps({"type": "thread.started", "thread_id": "th-1"}))
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 2000, "cached_input_tokens": 1500, "output_tokens": 200}}))
""",
    )
    codex = CodexAdapter(command=codex_cli, timeout_seconds=5.0)
    r_cdx = asyncio.run(codex.send_message("hi"))
    assert r_cdx.input_tokens == 2000
    assert r_cdx.cached_input_tokens == 1500
    assert r_cdx.output_tokens == 200
    assert r_cdx.cache_hit_rate == 0.75
