"""DebateEngine multi-round collaboration tests."""

import asyncio
from pathlib import Path

from agentduet.adapters import MockAdapter
from agentduet.config import DuetConfig
from agentduet.core import DebateEngine, SessionManager


def test_three_round_debate_cross_references_peers(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "data")
    gemini = MockAdapter("gemini", delay_seconds=0.01, persona="Theory")
    codex = MockAdapter("codex", delay_seconds=0.01, persona="Systems")
    session = SessionManager(cfg, {"gemini": gemini, "codex": codex})
    engine = DebateEngine(session)

    report = asyncio.run(
        engine.run("How to stabilize autoregressive video generation?", rounds=3)
    )

    assert len(report.rounds) == 3
    assert [r.phase for r in report.rounds] == ["proposal", "critique", "rebuttal"]
    assert "Debate Synthesis" in report.synthesis
    assert "GEMINI" in report.synthesis and "CODEX" in report.synthesis

    # Round 2 critique prompt sent to Gemini must include Codex's Round 1 output
    # ONCE via ContextManager delta (no double injection!).
    codex_r1 = report.rounds[0].responses[1].text
    gemini_r1 = report.rounds[0].responses[0].text
    assert gemini.received_prompts[1].count(codex_r1) == 1
    assert codex.received_prompts[1].count(gemini_r1) == 1
    # Round 3 rebuttal prompt must include Codex's Round 2 critique ONCE.
    codex_r2 = report.rounds[1].responses[1].text
    assert gemini.received_prompts[2].count(codex_r2) == 1
