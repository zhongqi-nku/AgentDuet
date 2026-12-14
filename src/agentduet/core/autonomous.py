"""Autonomous goal-driven multi-agent dialogue engine with Shared Blackboard."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
import time

from ..adapters.base import AdapterError, AgentResponse
from .blackboard import (
    STATE_BLOCK_SCHEMA_HINT,
    SharedBlackboard,
    StateUpdate,
    parse_agent_state_block,
)
from .session import SessionManager


VALID_MODES = ("unattended", "interactive")


@dataclass(slots=True)
class AutonomousTurn:
    """Single recorded step in an autonomous agent-to-agent dialogue."""

    turn_number: int
    speaker: str
    role: str
    response: AgentResponse
    clean_text: str
    state_update: StateUpdate
    blackboard_revision: int


@dataclass(slots=True)
class AutonomousReport:
    """Final outcome of an autonomous multi-agent dialogue."""

    goal: str
    mode: str
    participants: list[str]
    stop_reason: str  # "converged" | "max_turns" | "stagnated" | "failed" | "interrupted"
    turns: list[AutonomousTurn] = field(default_factory=list)
    blackboard: SharedBlackboard | None = None
    final_summary: str = ""


class AutonomousDialogueEngine:
    """Drive turn-by-turn autonomous conversation between two or more agents.

    Design principles:
    - **Shared Blackboard**: Each speaking agent updates `agreed`, `open_issues`,
      and `draft_summary` inline via a trailing `agentduet_state` JSON block.
    - **Delta Hand-off**: Each turn passes only the compact blackboard + the peer's
      latest message, keeping context bounded and avoiding duplicate history.
    - **Role Tension**: First participant acts as Proposer/Integrator; peer acts as
      Critic/Verifier to avoid premature sycophantic agreement.
    - **User-Selectable Mode**:
      - `unattended`: Never blocks on user input; defers `NEED_USER` questions to
        the final report and continues with best-effort assumptions.
      - `interactive`: Pauses when an agent signals `NEED_USER`, collects the user's
        decision via callback, records it on the blackboard, and resumes.
    """

    def __init__(self, session: SessionManager) -> None:
        self.session = session

    async def run(
        self,
        goal: str,
        *,
        max_turns: int = 6,
        mode: str = "unattended",
        participants: list[str] | None = None,
        on_turn_start: Callable[[int, str, str], None] | None = None,
        on_turn_complete: Callable[[AutonomousTurn, SharedBlackboard], None] | None = None,
        on_need_user: Callable[[str, str], Awaitable[str] | str] | None = None,
        output_path: Path | None = None,
    ) -> AutonomousReport:
        if max_turns < 2:
            raise ValueError("Autonomous dialogue requires max_turns >= 2")
        if mode not in VALID_MODES:
            raise ValueError(f"Unsupported mode {mode!r}; expected one of {VALID_MODES}")

        agents = list(participants or self.session.adapters.keys())
        if len(agents) < 2:
            raise ValueError("Autonomous dialogue requires at least two participating agents")

        blackboard = SharedBlackboard(goal=goal)
        report = AutonomousReport(
            goal=goal,
            mode=mode,
            participants=agents,
            stop_reason="max_turns",
            blackboard=blackboard,
        )

        self.session.context.add_turn(
            "user",
            f"/auto --mode {mode} --max-turns {max_turns} {goal}",
            targets=agents,
            metadata={"autonomous": True, "mode": mode, "max_turns": max_turns},
        )

        roles = self._assign_roles(agents)
        latest_status: dict[str, str] = {}
        last_peer_message: tuple[str, str] | None = None
        last_fingerprints: dict[str, str] = {}
        # Track per-agent priming & blackboard snapshot so static rules + full
        # blackboard are sent only ONCE per native session (maximizing KV cache).
        primed_agents: set[str] = set()
        seen_snapshots: dict[str, tuple[list[str], list[str], str, list[str]]] = {}
        stagnant_steps = 0
        consecutive_failures = 0

        for step in range(1, max_turns + 1):
            speaker = agents[(step - 1) % len(agents)]
            role = roles[speaker]

            if on_turn_start:
                on_turn_start(step, speaker, role)

            mem = self.session.context.ensure_agent(speaker)
            is_primed = speaker in primed_agents and bool(mem.native_session_id)
            prompt = self._build_turn_prompt(
                speaker=speaker,
                role=role,
                step=step,
                max_turns=max_turns,
                mode=mode,
                blackboard=blackboard,
                last_peer_message=last_peer_message,
                is_primed=is_primed,
                seen_snapshot=seen_snapshots.get(speaker),
            )

            resp = await self._invoke_agent(speaker, prompt)
            if not resp.ok:
                consecutive_failures += 1
                auto_turn = AutonomousTurn(
                    turn_number=step,
                    speaker=speaker,
                    role=role,
                    response=resp,
                    clean_text="",
                    state_update=StateUpdate(status="CONTINUE", parsed=False),
                    blackboard_revision=blackboard.revision,
                )
                report.turns.append(auto_turn)
                if on_turn_complete:
                    on_turn_complete(auto_turn, blackboard)
                if consecutive_failures >= len(agents):
                    report.stop_reason = "failed"
                    break
                continue

            consecutive_failures = 0
            clean_text, state_update = parse_agent_state_block(resp.text)
            changed = blackboard.apply_update(state_update)

            # Record clean display prose in shared context and sync agent cursor.
            recorded = self.session.context.add_turn(
                speaker,
                clean_text or resp.text,
                metadata={
                    "autonomous_turn": step,
                    "status": state_update.status,
                    "duration_seconds": round(resp.duration_seconds, 3),
                },
            )
            self.session.context.mark_agent_synced(
                speaker,
                up_to_turn_id=recorded.turn_id,
                native_session_id=resp.session_id,
            )
            if resp.session_id or mem.native_session_id:
                primed_agents.add(speaker)
            seen_snapshots[speaker] = blackboard.snapshot()

            auto_turn = AutonomousTurn(
                turn_number=step,
                speaker=speaker,
                role=role,
                response=AgentResponse(
                    agent=resp.agent,
                    text=clean_text or resp.text,
                    session_id=resp.session_id,
                    duration_seconds=resp.duration_seconds,
                    ok=True,
                    input_tokens=resp.input_tokens,
                    cached_input_tokens=resp.cached_input_tokens,
                    output_tokens=resp.output_tokens,
                    metadata=resp.metadata,
                ),
                clean_text=clean_text or resp.text,
                state_update=state_update,
                blackboard_revision=blackboard.revision,
            )
            report.turns.append(auto_turn)
            last_peer_message = (speaker, auto_turn.clean_text)
            latest_status[speaker] = state_update.status

            if on_turn_complete:
                on_turn_complete(auto_turn, blackboard)

            # Handle NEED_USER according to user-selected mode.
            if state_update.status == "NEED_USER":
                question = (
                    state_update.user_question
                    or "Agents requested human clarification on an open trade-off."
                )
                if mode == "interactive" and on_need_user is not None:
                    maybe_ans = on_need_user(speaker, question)
                    answer = (
                        await maybe_ans
                        if hasattr(maybe_ans, "__await__")
                        else str(maybe_ans)
                    )
                    answer = answer.strip()
                    if answer:
                        blackboard.record_user_decision(question, answer)
                        self.session.context.add_turn(
                            "user",
                            f"[Decision on {speaker.upper()}'s question] {answer}",
                            targets=agents,
                        )
                        latest_status.clear()
                        stagnant_steps = 0
                    else:
                        blackboard.defer_user_question(speaker, question)
                else:
                    blackboard.defer_user_question(speaker, question)
                    latest_status[speaker] = "CONTINUE"

            # Check normal convergence: every participant has spoken and agreed
            # CONVERGED, with no remaining open issues.
            if (
                step >= len(agents)
                and len(latest_status) == len(agents)
                and all(st == "CONVERGED" for st in latest_status.values())
                and not blackboard.open_issues
            ):
                report.stop_reason = "converged"
                break

            # Stagnation circuit breaker (only after each participant has spoken).
            fp = " ".join(auto_turn.clean_text.lower().split())[:200]
            repeated_text = last_fingerprints.get(speaker) == fp
            last_fingerprints[speaker] = fp
            if step > len(agents) and (not changed) and repeated_text:
                stagnant_steps += 1
                if stagnant_steps >= 2:
                    report.stop_reason = "stagnated"
                    break
            else:
                stagnant_steps = 0

        report.final_summary = self._render_final_report(report)
        self.session.context.add_turn(
            "coordinator",
            report.final_summary,
            metadata={
                "autonomous_final": True,
                "stop_reason": report.stop_reason,
                "mode": mode,
            },
        )
        self.session.save()

        if output_path is not None:
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(report.final_summary + "\n", encoding="utf-8")

        return report

    async def _invoke_agent(self, speaker: str, prompt: str) -> AgentResponse:
        adapter = self.session.adapters[speaker]
        mem = self.session.context.ensure_agent(speaker)
        started = time.perf_counter()
        try:
            return await adapter.send_message(
                prompt,
                session_id=mem.native_session_id,
                cwd=str(self.session.config.workspace),
            )
        except AdapterError as exc:
            return AgentResponse(
                agent=speaker,
                text="",
                session_id=mem.native_session_id,
                duration_seconds=time.perf_counter() - started,
                ok=False,
                error=exc.detail,
            )
        except Exception as exc:  # pragma: no cover - defensive guard
            return AgentResponse(
                agent=speaker,
                text="",
                session_id=mem.native_session_id,
                duration_seconds=time.perf_counter() - started,
                ok=False,
                error=str(exc),
            )

    @staticmethod
    def _assign_roles(agents: list[str]) -> dict[str, str]:
        roles: dict[str, str] = {}
        for idx, agent in enumerate(agents):
            if idx == 0:
                roles[agent] = "Proposer & Integrator"
            elif idx == 1:
                roles[agent] = "Critic & Verifier"
            else:
                roles[agent] = f"Reviewer #{idx}"
        return roles

    @staticmethod
    def _build_turn_prompt(
        *,
        speaker: str,
        role: str,
        step: int,
        max_turns: int,
        mode: str,
        blackboard: SharedBlackboard,
        last_peer_message: tuple[str, str] | None,
        is_primed: bool = False,
        seen_snapshot: tuple[list[str], list[str], str, list[str]] | None = None,
    ) -> str:
        # Warm native session path: append ONLY delta blackboard + latest peer
        # message + concise turn cue so static prefix stays 100% cached!
        if is_primed and seen_snapshot is not None:
            s_agreed, s_open, s_draft, s_decisions = seen_snapshot
            delta_block = blackboard.render_delta(
                seen_agreed=s_agreed,
                seen_open_issues=s_open,
                seen_draft=s_draft,
                seen_user_decisions=s_decisions,
            )
            sections = [
                f"[Autonomous Dialogue · Turn {step}/{max_turns}]",
                delta_block,
            ]
            if last_peer_message is not None:
                peer_name, peer_text = last_peer_message
                sections.append(f"[Latest Message From {peer_name.upper()}]\n{peer_text}")
            cue = (
                "Respond concisely to your peer's latest message, resolve remaining open issues, "
                "and append the updated `agentduet_state` JSON block."
            )
            if step == max_turns:
                cue += " Final turn budget—deliver your clearest converged summary."
            sections.append(f"[Turn Instruction]\n{cue}")
            return "\n\n".join(sections)

        # First turn for this agent (cold prefix): send static Role, Goal,
        # full Blackboard, and schema rules ONCE so they lock into KV cache.
        sections = [
            f"[Autonomous Dialogue · Turn {step}/{max_turns}]",
            f"You are {speaker.upper()} acting as **{role}**.",
            blackboard.render_for_prompt(),
        ]
        if last_peer_message is not None:
            peer_name, peer_text = last_peer_message
            sections.append(
                f"[Latest Message From {peer_name.upper()}]\n{peer_text}"
            )

        if step == 1:
            guidance = (
                "Propose a concrete, actionable initial solution that addresses the Goal. "
                "List key assumptions or trade-offs under `open_issues` for your peer to audit."
            )
        elif role == "Critic & Verifier":
            guidance = (
                "Audit your peer's proposal rigorously. Challenge weak assumptions, edge cases, "
                "or engineering risks. Lock points you genuinely agree with into `agreed`, keep "
                "unresolved items in `open_issues`, and update `draft_summary`. Only set "
                "`CONVERGED` if no concrete flaws remain."
            )
        else:
            guidance = (
                "Respond directly to your peer's critiques and revise the solution. "
                "Move resolved items into `agreed`, narrow or clear `open_issues`, and keep "
                "`draft_summary` updated with the converged plan."
            )

        if mode == "unattended":
            guidance += (
                " Mode is UNATTENDED: do not block waiting for the user; make pragmatic "
                "engineering assumptions and only record genuinely ambiguous user preferences "
                "in `user_question` if needed."
            )
        else:
            guidance += (
                " Mode is INTERACTIVE: if a crucial product/preference choice truly requires "
                "human input, set status to `NEED_USER` with a crisp `user_question`."
            )

        if step == max_turns:
            guidance += " This is the final turn budget—deliver your clearest converged summary."

        sections.append(f"[Turn Instruction]\n{guidance}")
        sections.append(STATE_BLOCK_SCHEMA_HINT)
        return "\n\n".join(sections)

    @staticmethod
    def _render_final_report(report: AutonomousReport) -> str:
        bb = report.blackboard
        assert bb is not None
        lines = [
            f"# Autonomous Dialogue Conclusion",
            "",
            f"- **Goal**: {report.goal}",
            f"- **Mode**: `{report.mode}`",
            f"- **Participants**: {', '.join(p.upper() for p in report.participants)}",
            f"- **Turns**: {len(report.turns)} · **Stop Reason**: `{report.stop_reason}`",
            "",
            "## Final Converged Draft",
            bb.draft_summary
            or (
                report.turns[-1].clean_text
                if report.turns and report.turns[-1].clean_text
                else "(No draft produced)"
            ),
            "",
            "## Locked Agreed Decisions",
        ]
        if bb.agreed:
            lines.extend(f"- {item}" for item in bb.agreed)
        else:
            lines.append("- (None explicitly locked)")

        if bb.open_issues:
            lines.extend(["", "## Remaining Open Issues"])
            lines.extend(f"- {item}" for item in bb.open_issues)

        if bb.user_decisions:
            lines.extend(["", "## Human Decisions Applied"])
            lines.extend(f"- {item}" for item in bb.user_decisions)

        if bb.deferred_user_questions:
            lines.extend(["", "## Deferred Questions For User"])
            lines.extend(f"- {item}" for item in bb.deferred_user_questions)

        return "\n".join(lines)
