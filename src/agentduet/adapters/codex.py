"""OpenAI Codex CLI adapter (`codex exec --json`)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import contextlib
import json
import time
from typing import Any

from .base import (
    AdapterError,
    AdapterTimeoutError,
    AgentAdapter,
    AgentResponse,
    StreamEvent,
)


def _extract_codex_events(
    raw_stdout: str,
) -> tuple[str, str | None, str | None, dict[str, Any], tuple[int | None, int | None, int | None]]:
    """Parse `codex exec --json` NDJSON event stream.

    Returns (final_text, thread_id, error_message, last_event, usage_tuple).
    """
    messages: list[str] = []
    deltas: list[str] = []
    thread_id: str | None = None
    error_message: str | None = None
    last_event: dict[str, Any] = {}
    usage_tuple: tuple[int | None, int | None, int | None] = (None, None, None)
    parsed_any = False

    for line in raw_stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        parsed_any = True
        last_event = event

        etype = str(event.get("type", ""))
        if etype == "thread.started" and isinstance(event.get("thread_id"), str):
            thread_id = event["thread_id"]
        elif isinstance(event.get("thread_id"), str) and not thread_id:
            thread_id = event["thread_id"]
        elif isinstance(event.get("session_id"), str) and not thread_id:
            thread_id = event["session_id"]

        usage = event.get("usage")
        if isinstance(usage, dict):
            inp = usage.get("input_tokens")
            cached = usage.get("cached_input_tokens")
            out = usage.get("output_tokens")
            if isinstance(inp, int) or isinstance(cached, int) or isinstance(out, int):
                usage_tuple = (
                    inp if isinstance(inp, int) else usage_tuple[0],
                    cached if isinstance(cached, int) else usage_tuple[1],
                    out if isinstance(out, int) else usage_tuple[2],
                )

        if etype in ("error", "turn.failed"):
            err = event.get("error") or event.get("message")
            if isinstance(err, dict):
                error_message = str(err.get("message") or err)
            elif err:
                error_message = str(err)

        # Codex exec JSON emits item.completed with item.type == "agent_message".
        item = event.get("item")
        if isinstance(item, dict):
            item_type = str(item.get("type", ""))
            if item_type in ("agent_message", "assistant_message", "message"):
                text = _item_text(item)
                if text:
                    messages.append(text)

        # Handle delta/text events if emitted by newer versions or mocks.
        if etype.endswith(".delta") and isinstance(event.get("delta"), str):
            deltas.append(event["delta"])
        elif isinstance(event.get("text"), str) and etype in ("agent_message", "message", "result"):
            messages.append(event["text"])

    if messages:
        return "\n\n".join(messages).strip(), thread_id, error_message, last_event, usage_tuple
    if deltas:
        return "".join(deltas).strip(), thread_id, error_message, last_event, usage_tuple
    if not parsed_any:
        return raw_stdout.strip(), None, None, {}, usage_tuple
    return "", thread_id, error_message, last_event, usage_tuple


def _item_text(item: dict[str, Any]) -> str:
    if isinstance(item.get("text"), str):
        return item["text"]
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for entry in content:
            if isinstance(entry, dict) and isinstance(entry.get("text"), str):
                parts.append(entry["text"])
        return "".join(parts)
    return ""


class CodexAdapter(AgentAdapter):
    """Adapter invoking OpenAI Codex CLI (`codex exec --json`)."""

    def __init__(
        self,
        name: str = "codex",
        display_name: str = "CODEX (Codex CLI)",
        command: str = "codex",
        *,
        model: str | None = None,
        extra_args: list[str] | None = None,
        timeout_seconds: float = 180.0,
    ) -> None:
        super().__init__(
            name=name,
            display_name=display_name,
            command=command,
            timeout_seconds=timeout_seconds,
        )
        self.model = model
        self.extra_args = list(extra_args or [])
        self._active_proc: asyncio.subprocess.Process | None = None

    def _build_command(self, message: str, *, session_id: str | None) -> list[str]:
        active_sid = session_id or self._native_session_id
        cmd = [self.command, "exec"]
        if active_sid:
            cmd.extend(["resume", active_sid])
        cmd.append("--json")
        if self.model:
            cmd.extend(["-c", f'model="{self.model}"'])
        cmd.extend(self.extra_args)
        cmd.append(message)
        return cmd

    async def send_message(
        self,
        message: str,
        *,
        session_id: str | None = None,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> AgentResponse:
        started = time.perf_counter()
        effective_timeout = self.timeout_seconds if timeout is None else timeout
        cmd = self._build_command(message, session_id=session_id)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
        except FileNotFoundError as exc:
            raise AdapterError(
                self.name,
                f"CLI binary '{self.command}' not found. Install Codex CLI or run with --demo.",
            ) from exc

        self._active_proc = proc
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=effective_timeout
            )
        except asyncio.TimeoutError as exc:
            await self._terminate_process(proc)
            raise AdapterTimeoutError(
                self.name,
                f"Timed out after {effective_timeout:.1f}s",
            ) from exc
        except asyncio.CancelledError:
            await self._terminate_process(proc)
            raise
        finally:
            if self._active_proc is proc:
                self._active_proc = None

        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        duration = time.perf_counter() - started

        text, thread_id, event_error, metadata, (inp_tok, cached_tok, out_tok) = _extract_codex_events(stdout)
        if thread_id:
            self._native_session_id = thread_id

        if proc.returncode != 0:
            detail = event_error or stderr or text or f"exited with code {proc.returncode}"
            raise AdapterError(
                self.name,
                detail,
                returncode=proc.returncode,
                stderr=stderr,
            )

        if event_error and not text:
            raise AdapterError(self.name, event_error, stderr=stderr)

        return AgentResponse(
            agent=self.name,
            text=text,
            session_id=thread_id or self._native_session_id,
            duration_seconds=duration,
            ok=True,
            input_tokens=inp_tok,
            cached_input_tokens=cached_tok,
            output_tokens=out_tok,
            metadata=metadata,
        )

    async def stream_response(
        self,
        message: str,
        *,
        session_id: str | None = None,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> AsyncIterator[StreamEvent]:
        effective_timeout = self.timeout_seconds if timeout is None else timeout
        cmd = self._build_command(message, session_id=session_id)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
        except FileNotFoundError as exc:
            raise AdapterError(
                self.name,
                f"CLI binary '{self.command}' not found.",
            ) from exc

        self._active_proc = proc
        messages: list[str] = []
        thread_id = session_id or self._native_session_id
        deadline = time.monotonic() + effective_timeout

        try:
            assert proc.stdout is not None
            while True:
                remaining = max(0.05, deadline - time.monotonic())
                try:
                    raw_line = await asyncio.wait_for(
                        proc.stdout.readline(), timeout=remaining
                    )
                except asyncio.TimeoutError as exc:
                    await self._terminate_process(proc)
                    raise AdapterTimeoutError(
                        self.name, f"Stream timed out after {effective_timeout:.1f}s"
                    ) from exc
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                if isinstance(event.get("thread_id"), str):
                    thread_id = event["thread_id"]
                    self._native_session_id = thread_id
                item = event.get("item")
                if isinstance(item, dict) and item.get("type") in (
                    "agent_message",
                    "assistant_message",
                    "message",
                ):
                    text = _item_text(item)
                    if text:
                        messages.append(text)
                        yield StreamEvent(
                            agent=self.name,
                            kind="delta",
                            text=text,
                            session_id=thread_id,
                            raw=event,
                        )
            await proc.wait()
            stderr = (
                (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
                if proc.stderr
                else ""
            )
            if proc.returncode != 0:
                raise AdapterError(
                    self.name,
                    stderr or f"exited with code {proc.returncode}",
                    returncode=proc.returncode,
                    stderr=stderr,
                )
            yield StreamEvent(
                agent=self.name,
                kind="done",
                text="\n\n".join(messages).strip(),
                session_id=thread_id,
            )
        finally:
            if self._active_proc is proc:
                self._active_proc = None

    async def interrupt(self) -> None:
        if self._active_proc is not None:
            await self._terminate_process(self._active_proc)

    @staticmethod
    async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()
