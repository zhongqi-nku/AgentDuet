"""Base abstractions for CLI-backed coding agent adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
import shutil
from typing import Any


class AdapterError(RuntimeError):
    """Raised when an external agent CLI invocation fails."""

    def __init__(
        self,
        agent: str,
        message: str,
        *,
        returncode: int | None = None,
        stderr: str = "",
    ) -> None:
        super().__init__(f"[{agent}] {message}")
        self.agent = agent
        self.detail = message
        self.returncode = returncode
        self.stderr = stderr


class AdapterTimeoutError(AdapterError):
    """Raised when an external agent CLI exceeds its configured timeout."""


@dataclass(slots=True)
class AdapterHealth:
    """Availability status of an adapter's backing CLI."""

    agent: str
    command: str
    available: bool
    resolved_path: str | None = None
    note: str = ""


@dataclass(slots=True)
class StreamEvent:
    """Single incremental event emitted by a streaming adapter."""

    agent: str
    kind: str  # "delta" | "status" | "done" | "error"
    text: str = ""
    session_id: str | None = None
    raw: dict[str, Any] | None = None


@dataclass(slots=True)
class AgentResponse:
    """Normalized result returned by an agent turn."""

    agent: str
    text: str
    session_id: str | None = None
    duration_seconds: float = 0.0
    ok: bool = True
    error: str | None = None
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def cache_hit_rate(self) -> float | None:
        if not self.input_tokens or self.cached_input_tokens is None:
            return None
        return max(0.0, min(1.0, self.cached_input_tokens / self.input_tokens))


class AgentAdapter(ABC):
    """Unified interface for all coding agent CLI providers.

    v0.1 adapters wrap CLI subprocesses (`agy -p`, `codex exec --json`).
    v0.2 adapters can implement the exact same interface over ACP (`agy acp`)
    and `codex app-server` without changing router, context, or debate code.
    """

    def __init__(
        self,
        name: str,
        display_name: str,
        command: str,
        *,
        timeout_seconds: float = 180.0,
    ) -> None:
        self.name = name
        self.display_name = display_name
        self.command = command
        self.timeout_seconds = timeout_seconds
        self._native_session_id: str | None = None

    @property
    def native_session_id(self) -> str | None:
        return self._native_session_id

    def start_session(self) -> None:
        """Reset any bound native CLI session ID so the next turn starts fresh."""
        self._native_session_id = None

    def resume_session(self, session_id: str | None) -> None:
        """Bind a previously captured native CLI session/thread ID."""
        self._native_session_id = session_id

    def health_check(self) -> AdapterHealth:
        """Check whether the backing CLI binary is discoverable on PATH."""
        resolved = shutil.which(self.command)
        return AdapterHealth(
            agent=self.name,
            command=self.command,
            available=resolved is not None,
            resolved_path=resolved,
            note="ready" if resolved else f"'{self.command}' not found on PATH",
        )

    @abstractmethod
    async def send_message(
        self,
        message: str,
        *,
        session_id: str | None = None,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> AgentResponse:
        """Send a prompt to the agent and return the normalized response."""

    async def stream_response(
        self,
        message: str,
        *,
        session_id: str | None = None,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Yield incremental events; defaults to wrapping `send_message`."""
        response = await self.send_message(
            message, session_id=session_id, cwd=cwd, timeout=timeout
        )
        if response.ok:
            if response.text:
                yield StreamEvent(
                    agent=self.name,
                    kind="delta",
                    text=response.text,
                    session_id=response.session_id,
                )
            yield StreamEvent(
                agent=self.name,
                kind="done",
                text=response.text,
                session_id=response.session_id,
            )
        else:
            yield StreamEvent(
                agent=self.name,
                kind="error",
                text=response.error or "unknown adapter error",
            )

    @abstractmethod
    async def interrupt(self) -> None:
        """Abort any currently running request cleanly."""
