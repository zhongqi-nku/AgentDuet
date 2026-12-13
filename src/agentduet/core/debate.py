"""Structured multi-round Debate Engine for cross-agent collaboration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..adapters.base import AgentResponse
from .session import SessionManager


@dataclass(slots=True)
class DebateRound:
    """Outcome of a single structured debate round."""

    round_number: int
    phase: str  # "proposal" | "critique" | "rebuttal"
    responses: list[AgentResponse] = field(default_factory=list)


@dataclass(slots=True)
class DebateReport:
    """Complete multi-round debate transcript and final synthesis."""

    topic: str
    participants: list[str]
    rounds: list[DebateRound] = field(default_factory=list)
    synthesis: str = ""
    synthesizer: str = "coordinator"


class DebateEngine:
    """Orchestrate structured multi-round discussions between two or more agents.

    Protocol:
    - Round 1 (`proposal`): Each agent proposes a solution independently in parallel.
    - Round 2..N-1 (`critique`): Each agent explicitly references and critiques peer
      proposals, identifying assumptions, risks, and missing trade-offs.
    - Final Round (`rebuttal`, when rounds >= 3): Each agent responds to peer critiques
      and refines its recommendation.
    - Synthesis: Produces a concise final report summarizing consensus, concrete
      action plan, and unresolved disagreements.
    """

    def __init__(self, session: SessionManager) -> None:
        self.session = session

    async def run(
        self,
        topic: str,
        *,
        rounds: int = 3,
        participants: list[str] | None = None,
        on_round_start: Callable[[int, str], None] | None = None,
        on_round_complete: Callable[[DebateRound], None] | None = None,
    ) -> DebateReport:
        if rounds < 1:
            raise ValueError("Debate rounds must be >= 1")

        agents = list(participants or self.session.adapters.keys())
        if len(agents) < 2:
            raise ValueError("Debate requires at least two participating agents")

        report = DebateReport(topic=topic, participants=agents)
        self.session.context.add_turn(
            "user",
            f"/debate {rounds} {topic}",
            targets=agents,
            metadata={"debate": True, "rounds": rounds},
        )

        previous_outputs: dict[str, str] = {}

        for r in range(1, rounds + 1):
            if r == 1:
                phase = "proposal"
            elif r < rounds or rounds == 2:
                phase = "critique"
            else:
                phase = "rebuttal"

            if on_round_start:
                on_round_start(r, phase)

            overrides = self._build_round_instructions(
                topic=topic,
                round_number=r,
                phase=phase,
                agents=agents,
                previous_outputs=previous_outputs,
            )
            prompt = self._build_round_prompt(topic=topic, round_number=r, phase=phase)

            responses = await self.session.ask(
                agents,
                prompt,
                record_user_turn=False,
                instruction_overrides=overrides,
            )
            debate_round = DebateRound(
                round_number=r,
                phase=phase,
                responses=responses,
            )
            report.rounds.append(debate_round)
            for resp in responses:
                if resp.ok and resp.text:
                    previous_outputs[resp.agent] = resp.text

            if on_round_complete:
                on_round_complete(debate_round)

        report.synthesis = self._build_synthesis(report)
        self.session.context.add_turn(
            "coordinator",
            report.synthesis,
            metadata={"debate_synthesis": True, "topic": topic},
        )
        self.session.save()
        return report

    @staticmethod
    def _build_round_prompt(*, topic: str, round_number: int, phase: str) -> str:
        if phase == "proposal":
            return f"[Debate Round {round_number} - Independent Proposal]\nTopic: {topic}"
        if phase == "critique":
            return (
                f"[Debate Round {round_number} - Cross-Critique]\n"
                f"Topic: {topic}\n"
                "Critique your peer's proposal directly by quoting or citing their concrete claims."
            )
        return (
            f"[Debate Round {round_number} - Response & Convergence]\n"
            f"Topic: {topic}\n"
            "Respond to the critiques raised against your proposal and state your refined plan "
            "plus any remaining disagreements."
        )

    @staticmethod
    def _build_round_instructions(
        *,
        topic: str,
        round_number: int,
        phase: str,
        agents: list[str],
        previous_outputs: dict[str, str],
    ) -> dict[str, str]:
        instructions: dict[str, str] = {}
        for agent in agents:
            peers = [p for p in agents if p != agent]
            if phase == "proposal":
                instructions[agent] = (
                    f"You are {agent.upper()} in Round {round_number} of a structured debate on: {topic}. "
                    "Propose a clear, actionable technical solution with explicit assumptions and trade-offs."
                )
            elif phase == "critique":
                peer_blocks = "\n\n".join(
                    f"Peer {p.upper()} wrote:\n{previous_outputs.get(p, '(no response)')}"
                    for p in peers
                )
                instructions[agent] = (
                    f"You are {agent.upper()} in Round {round_number} (Cross-Critique). "
                    "Directly examine your peer's proposal below. Point out strong ideas, "
                    "concrete weaknesses, edge cases, and what you would change.\n\n"
                    f"{peer_blocks}"
                )
            else:
                peer_blocks = "\n\n".join(
                    f"Peer {p.upper()}'s latest critique:\n{previous_outputs.get(p, '(no response)')}"
                    for p in peers
                )
                instructions[agent] = (
                    f"You are {agent.upper()} in Round {round_number} (Rebuttal & Convergence). "
                    "Address each critique from your peer, concede where appropriate, "
                    "propose a merged solution, and list any unresolved disagreements.\n\n"
                    f"{peer_blocks}"
                )
        return instructions

    @staticmethod
    def _build_synthesis(report: DebateReport) -> str:
        lines = [
            f"## Debate Synthesis: {report.topic}",
            "",
            f"- **Participants**: {', '.join(p.upper() for p in report.participants)}",
            f"- **Rounds completed**: {len(report.rounds)}",
            "",
            "### Final Positions by Agent",
        ]
        latest: dict[str, AgentResponse] = {}
        failures: list[str] = []
        for rnd in report.rounds:
            for resp in rnd.responses:
                if resp.ok:
                    latest[resp.agent] = resp
                else:
                    failures.append(
                        f"- Round {rnd.round_number} ({resp.agent.upper()}): {resp.error}"
                    )

        for agent in report.participants:
            resp = latest.get(agent)
            if resp:
                summary = " ".join(resp.text.split())
                if len(summary) > 400:
                    summary = summary[:397] + "..."
                lines.append(f"- **{agent.upper()}**: {summary}")
            else:
                lines.append(f"- **{agent.upper()}**: (no successful response)")

        if failures:
            lines.extend(["", "### Faults Observed", *failures])

        lines.extend(
            [
                "",
                "### Next Step",
                "Use `both, synthesize a single implementation checklist from the debate above` "
                "or address one agent directly with `gemini, ...` / `codex, ...`.",
            ]
        )
        return "\n".join(lines)
