"""Google Antigravity (Gemini) CLI adapter (`agy`)."""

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


def _extract_agy_payload(raw_stdout: str) -> tuple[str, str | None, dict[str, Any]]:
    """Parse `agy -p --output-format json` or NDJSON/plain output safely."""
    stripped = raw_stdout.strip()
    if not stripped:
        return "", None, {}

    # Try single JSON object first.
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            text = _extract_text_from_dict(parsed)
            sid = _extract_session_id(parsed)
            return text, sid, parsed
    except json.JSONDecodeError:
        pass

    # Fallback: try NDJSON (stream-json lines).
    chunks: list[str] = []
    session_id: str | None = None
    last_obj: dict[str, Any] = {}
    parsed_any_json = False
    for line in stripped.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        parsed_any_json = True
        last_obj = obj
        sid = _extract_session_id(obj)
        if sid:
            session_id = sid
        piece = _extract_text_from_dict(obj)
        if piece:
            if obj.get("type") in ("result", "final", "response") and chunks:
                chunks = [piece]
            else:
                chunks.append(piece)

    if parsed_any_json and chunks:
        return "".join(chunks).strip(), session_id, last_obj

    # Plain text fallback.
    return stripped, None, {}


def _extract_session_id(obj: dict[str, Any]) -> str | None:
    for key in ("conversation_id", "conversationId", "session_id", "sessionId", "id"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _extract_usage(obj: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    """Extract (input_tokens, cached_input_tokens, output_tokens) from CLI JSON."""
    usage = obj.get("usage") or obj.get("usageMetadata") or obj.get("stats") or obj
    if not isinstance(usage, dict):
        return None, None, None

    def _first_int(*keys: str) -> int | None:
        for k in keys:
            val = usage.get(k)
            if isinstance(val, int) and not isinstance(val, bool):
                return val
        return None

    inp = _first_int("input_tokens", "prompt_tokens", "promptTokenCount")
    cached = _first_int(
        "cached_input_tokens",
        "cache_read_input_tokens",
        "cachedContentTokenCount",
        "cached_tokens",
    )
    out = _first_int("output_tokens", "completion_tokens", "candidatesTokenCount")
    return inp, cached, out


def _extract_text_from_dict(obj: dict[str, Any]) -> str:
    for key in ("result", "response", "text", "content", "delta", "output"):
        val = obj.get(key)
        if isinstance(val, str) and val:
            return val
    message = obj.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                p.get("text", "")
                for p in content
                if isinstance(p, dict) and isinstance(p.get("text"), str)
            ]
            if parts:
                return "".join(parts)
    return ""


class AntigravityAdapter(AgentAdapter):
    """Adapter invoking Google Antigravity CLI (`agy -p`)."""

    def __init__(
        self,
        name: str = "gemini",
        display_name: str = "GEMINI (Antigravity CLI)",
        command: str = "agy",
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

    def _build_command(
        self,
        message: str,
        *,
        session_id: str | None,
        output_format: str = "json",
    ) -> list[str]:
        cmd = [self.command, "-p", message, "--output-format", output_format]
        active_sid = session_id or self._native_session_id
        if active_sid:
            cmd.extend(["--conversation", active_sid])
        if self.model:
            cmd.extend(["--model", self.model])
        cmd.extend(self.extra_args)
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
        cmd = self._build_command(message, session_id=session_id, output_format="json")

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
                f"CLI binary '{self.command}' not found. Install Antigravity CLI or run with --demo.",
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

        if proc.returncode != 0:
            detail = stderr or stdout.strip() or f"exited with code {proc.returncode}"
            raise AdapterError(
                self.name,
                detail,
                returncode=proc.returncode,
                stderr=stderr,
            )

        text, native_sid, metadata = _extract_agy_payload(stdout)
        if native_sid:
            self._native_session_id = native_sid
        inp_tok, cached_tok, out_tok = _extract_usage(metadata)

        return AgentResponse(
            agent=self.name,
            text=text,
            session_id=native_sid or self._native_session_id,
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
        cmd = self._build_command(
            message, session_id=session_id, output_format="stream-json"
        )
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
        accumulated: list[str] = []
        native_sid = session_id or self._native_session_id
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
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    accumulated.append(line)
                    yield StreamEvent(agent=self.name, kind="delta", text=line + "\n")
                    continue

                if isinstance(obj, dict):
                    sid = _extract_session_id(obj)
                    if sid:
                        native_sid = sid
                        self._native_session_id = sid
                    piece = _extract_text_from_dict(obj)
                    if piece:
                        accumulated.append(piece)
                        yield StreamEvent(
                            agent=self.name,
                            kind="delta",
                            text=piece,
                            session_id=native_sid,
                            raw=obj,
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
                text="".join(accumulated).strip(),
                session_id=native_sid,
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
