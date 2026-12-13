"""Deterministic mock adapter for `--demo` mode and offline tests."""

from __future__ import annotations

import asyncio
import time
import uuid

from .base import AdapterHealth, AgentAdapter, AgentResponse


class MockAdapter(AgentAdapter):
    """In-memory adapter simulating a coding agent with configurable latency."""

    def __init__(
        self,
        name: str,
        display_name: str | None = None,
        *,
        delay_seconds: float = 0.05,
        persona: str = "",
        fail_with: Exception | None = None,
    ) -> None:
        super().__init__(
            name=name,
            display_name=display_name or f"{name.upper()} (Mock CLI)",
            command=f"mock-{name}",
        )
        self.delay_seconds = delay_seconds
        self.persona = persona
        self.fail_with = fail_with
        self.received_prompts: list[str] = []

    def health_check(self) -> AdapterHealth:
        return AdapterHealth(
            agent=self.name,
            command=self.command,
            available=True,
            resolved_path="<builtin:mock>",
            note="demo/mock mode",
        )

    async def send_message(
        self,
        message: str,
        *,
        session_id: str | None = None,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> AgentResponse:
        started = time.perf_counter()
        self.received_prompts.append(message)
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)
        if self.fail_with is not None:
            raise self.fail_with

        if not self._native_session_id:
            self._native_session_id = session_id or f"mock-{self.name}-{uuid.uuid4().hex[:8]}"

        if "[Autonomous Dialogue" in message:
            reply = self._autonomous_demo_reply(message)
        else:
            last_line = [ln.strip() for ln in message.splitlines() if ln.strip()][-1]
            prefix = f"[{self.persona}] " if self.persona else ""
            reply = (
                f"{prefix}{self.name.capitalize()} perspective on: {last_line[:160]}\n"
                f"- Key point: analyzed within shared context (native session {self._native_session_id})."
            )
        return AgentResponse(
            agent=self.name,
            text=reply,
            session_id=self._native_session_id,
            duration_seconds=time.perf_counter() - started,
            ok=True,
        )

    def _autonomous_demo_reply(self, prompt: str) -> str:
        import json
        import re

        m = re.search(r"Turn (\d+)/(\d+)", prompt)
        turn = int(m.group(1)) if m else len(self.received_prompts)
        if turn == 1:
            body = (
                f"Initial architecture proposal from {self.name.upper()}: "
                "use a bounded ring buffer with a shared blackboard state snapshot."
            )
            state = {
                "status": "CONTINUE",
                "agreed": ["Use bounded context with shared blackboard"],
                "open_issues": ["How to handle backpressure and failure fallback?"],
                "draft_summary": "Ring-buffer streaming pipeline with shared blackboard state.",
                "user_question": None,
            }
        elif turn == 2:
            body = (
                f"{self.name.upper()} audit: ring buffer is solid, but we must add explicit "
                "circuit-breaker timeouts and atomic persistence on fallback."
            )
            state = {
                "status": "CONTINUE",
                "agreed": [
                    "Use bounded context with shared blackboard",
                    "Add circuit-breaker timeouts and atomic fallback",
                ],
                "open_issues": ["Confirm final acceptance checklist"],
                "draft_summary": "Bounded ring-buffer pipeline + circuit-breaker timeouts + atomic fallback.",
                "user_question": None,
            }
        else:
            body = (
                f"{self.name.upper()} verification: all open issues are resolved. "
                "The converged architecture is ready for implementation."
            )
            state = {
                "status": "CONVERGED",
                "agreed": [
                    "Use bounded context with shared blackboard",
                    "Add circuit-breaker timeouts and atomic fallback",
                    "Verify with automated unit and fault-isolation tests",
                ],
                "open_issues": [],
                "draft_summary": (
                    "Bounded ring-buffer pipeline with shared blackboard state, "
                    "circuit-breaker timeouts, atomic fallback, and automated fault-isolation tests."
                ),
                "user_question": None,
            }
        return f"{body}\n\n```agentduet_state\n{json.dumps(state, indent=2)}\n```"

    async def interrupt(self) -> None:
        return None
