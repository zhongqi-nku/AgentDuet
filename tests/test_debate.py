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

    # Round 2 critique prompt sent to Gemini must include Codex's Round 1 output.
    assert "Peer CODEX wrote:" in gemini.received_prompts[1]
    assert "Peer GEMINI wrote:" in codex.received_prompts[1]
    # Round 3 rebuttal prompt must include Round 2 critique.
    assert "Peer CODEX's latest critique:" in gemini.received_prompts[2]
