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

    async def interrupt(self) -> None:
        return None
