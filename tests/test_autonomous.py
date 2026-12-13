"""Tests for SharedBlackboard parsing and AutonomousDialogueEngine."""

import asyncio
import json
from pathlib import Path

from agentduet.adapters import AgentAdapter, AgentResponse, MockAdapter
from agentduet.config import DuetConfig
from agentduet.core import (
    AutonomousDialogueEngine,
    SessionManager,
    parse_agent_state_block,
)


class ScriptedAdapter(AgentAdapter):
    """Deterministic adapter returning pre-scripted responses turn-by-turn."""

    def __init__(self, name: str, replies: list[str]) -> None:
        super().__init__(name=name, display_name=name.upper(), command=f"scripted-{name}")
        self._replies = list(replies)
        self.received_prompts: list[str] = []

    async def send_message(self, message, *, session_id=None, cwd=None, timeout=None):
        self.received_prompts.append(message)
        text = self._replies.pop(0) if self._replies else "No more scripted replies."
        return AgentResponse(
            agent=self.name,
            text=text,
            session_id=session_id or f"sid-{self.name}",
            duration_seconds=0.01,
            ok=True,
        )

    async def interrupt(self) -> None:
        return None


def _with_state(prose: str, state: dict) -> str:
    return f"{prose}\n\n```agentduet_state\n{json.dumps(state)}\n```"


def test_parse_agent_state_block_strips_fence_and_handles_malformed():
    raw = _with_state(
        "Here is my proposal.",
        {
            "status": "CONVERGED",
            "agreed": ["Use ring buffer"],
            "open_issues": [],
            "draft_summary": "Ring buffer design",
            "user_question": None,
        },
    )
    clean, update = parse_agent_state_block(raw)
    assert clean == "Here is my proposal."
    assert update.parsed is True
    assert update.status == "CONVERGED"
    assert update.agreed == ["Use ring buffer"]
    assert update.open_issues == []

    # Malformed output never raises.
    bad_clean, bad_update = parse_agent_state_block("Plain text without state block.")
    assert bad_clean == "Plain text without state block."
    assert bad_update.parsed is False
    assert bad_update.status == "CONTINUE"


def test_autonomous_unattended_converges_early_and_writes_output(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "data")
    adapters = {
        "gemini": MockAdapter("gemini", delay_seconds=0.0),
        "codex": MockAdapter("codex", delay_seconds=0.0),
    }
    session = SessionManager(cfg, adapters)
    engine = AutonomousDialogueEngine(session)
    out_file = tmp_path / "out" / "conclusion.md"

    report = asyncio.run(
        engine.run(
            "Design a streaming buffer",
            max_turns=8,
            mode="unattended",
            output_path=out_file,
        )
    )

    assert report.stop_reason == "converged"
    # MockAdapter converges on turn 3 (gemini) and turn 4 (codex) -> stops at 4 < 8!
    assert len(report.turns) == 4
    assert report.blackboard is not None
    assert report.blackboard.open_issues == []
    assert len(report.blackboard.agreed) >= 3
    assert out_file.is_file()
    assert "Final Converged Draft" in out_file.read_text(encoding="utf-8")


def test_need_user_unattended_defers_while_interactive_asks_human(tmp_path: Path):
    # Case 1: Unattended mode defers NEED_USER without blocking.
    cfg1 = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "d1")
    g1 = ScriptedAdapter(
        "gemini",
        [
            _with_state(
                "Need user choice on latency vs accuracy.",
                {
                    "status": "NEED_USER",
                    "agreed": ["Use W8A8"],
                    "open_issues": ["Latency vs quality preference"],
                    "draft_summary": "Draft v1",
                    "user_question": "Prefer <200ms latency or higher PSNR?",
                },
            ),
            _with_state(
                "Proceeding with balanced default.",
                {
                    "status": "CONVERGED",
                    "agreed": ["Use W8A8", "Balanced default"],
                    "open_issues": [],
                    "draft_summary": "Balanced W8A8 plan",
                    "user_question": None,
                },
            ),
        ],
    )
    c1 = ScriptedAdapter(
        "codex",
        [
            _with_state(
                "Agreed on balanced default.",
                {
                    "status": "CONVERGED",
                    "agreed": ["Use W8A8", "Balanced default"],
                    "open_issues": [],
                    "draft_summary": "Balanced W8A8 plan",
                    "user_question": None,
                },
            ),
            _with_state(
                "Confirmed.",
                {
                    "status": "CONVERGED",
                    "agreed": ["Use W8A8", "Balanced default"],
                    "open_issues": [],
                    "draft_summary": "Balanced W8A8 plan",
                    "user_question": None,
                },
            ),
        ],
    )
    s1 = SessionManager(cfg1, {"gemini": g1, "codex": c1})
    r1 = asyncio.run(
        AutonomousDialogueEngine(s1).run("Quantization plan", max_turns=4, mode="unattended")
    )
    assert r1.blackboard is not None
    assert any("Prefer <200ms" in q for q in r1.blackboard.deferred_user_questions)
    assert "Deferred Questions For User" in r1.final_summary

    # Case 2: Interactive mode pauses, invokes callback, and injects user's decision.
    cfg2 = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "d2")
    g2 = ScriptedAdapter(
        "gemini",
        [
            _with_state(
                "Need user preference.",
                {
                    "status": "NEED_USER",
                    "agreed": [],
                    "open_issues": ["Target latency budget"],
                    "draft_summary": "Draft v1",
                    "user_question": "Prefer <200ms latency or higher PSNR?",
                },
            ),
            _with_state(
                "Applied <200ms constraint.",
                {
                    "status": "CONVERGED",
                    "agreed": ["Strict <200ms budget"],
                    "open_issues": [],
                    "draft_summary": "Low-latency <200ms plan",
                    "user_question": None,
                },
            ),
        ],
    )
    c2 = ScriptedAdapter(
        "codex",
        [
            _with_state(
                "Verified <200ms plan.",
                {
                    "status": "CONVERGED",
                    "agreed": ["Strict <200ms budget"],
                    "open_issues": [],
                    "draft_summary": "Low-latency <200ms plan",
                    "user_question": None,
                },
            ),
        ],
    )
    asked: list[tuple[str, str]] = []

    def _answer(speaker: str, question: str) -> str:
        asked.append((speaker, question))
        return "Strict <200ms latency"

    s2 = SessionManager(cfg2, {"gemini": g2, "codex": c2})
    r2 = asyncio.run(
        AutonomousDialogueEngine(s2).run(
            "Quantization plan",
            max_turns=4,
            mode="interactive",
            on_need_user=_answer,
        )
    )
    assert len(asked) == 1
    assert r2.stop_reason == "converged"
    assert r2.blackboard is not None
    assert any("Strict <200ms latency" in d for d in r2.blackboard.user_decisions)
    # Codex's prompt must contain the user's binding decision on the blackboard.
    assert "Strict <200ms latency" in c2.received_prompts[0]


def test_stagnation_circuit_breaker(tmp_path: Path):
    cfg = DuetConfig(workspace=tmp_path, data_dir=tmp_path / "d3")
    loop_reply = _with_state(
        "Still thinking about the same thing.",
        {
            "status": "CONTINUE",
            "agreed": [],
            "open_issues": ["Unresolved issue X"],
            "draft_summary": "Same draft",
            "user_question": None,
        },
    )
    g = ScriptedAdapter("gemini", [loop_reply] * 6)
    c = ScriptedAdapter("codex", [loop_reply] * 6)
    session = SessionManager(cfg, {"gemini": g, "codex": c})

    report = asyncio.run(
        AutonomousDialogueEngine(session).run("Loop test", max_turns=10, mode="unattended")
    )
    assert report.stop_reason == "stagnated"
    assert len(report.turns) < 10
