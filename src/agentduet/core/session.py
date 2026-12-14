"""Session manager orchestrating routing, parallel calls, fault isolation, and persistence."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import time
import uuid

from ..adapters.base import AdapterError, AgentAdapter, AgentResponse
from ..config import DuetConfig
from ..storage.history import SessionRecord, SessionStore
from .context import ContextManager


class SessionManager:
    """High-level coordinator owning active session state, adapters, and persistence."""

    def __init__(
        self,
        config: DuetConfig,
        adapters: dict[str, AgentAdapter],
        *,
        session_id: str | None = None,
        title: str | None = None,
    ) -> None:
        self.config = config
        self.adapters = adapters
        self.store = SessionStore(config.sessions_dir)
        self.session_id = session_id or self._new_session_id()
        self.title = title or f"Session {self.session_id}"
        self.created_at = datetime.now(timezone.utc).isoformat()
        role_prompts = {
            name: config.agents[name].role_prompt
            for name in adapters
            if name in config.agents
        }
        self.context = ContextManager(
            agent_roles=role_prompts,
            max_shared_turns=config.max_shared_turns,
            max_context_chars=config.max_context_chars,
        )

    @staticmethod
    def _new_session_id() -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return f"{stamp}-{uuid.uuid4().hex[:4]}"

    async def ask(
        self,
        targets: list[str],
        message: str,
        *,
        record_user_turn: bool = True,
        instruction_overrides: dict[str, str] | None = None,
    ) -> list[AgentResponse]:
        """Dispatch `message` to one or more agents concurrently with fault isolation."""
        valid_targets = [t for t in targets if t in self.adapters]
        if not valid_targets:
            raise ValueError(f"No matching agents found for targets={targets}")

        user_turn = None
        if record_user_turn:
            user_turn = self.context.add_turn("user", message, targets=valid_targets)

        exclude_ids = {user_turn.turn_id} if user_turn is not None else set()
        overrides = instruction_overrides or {}

        # Snapshot the highest turn ID visible to this parallel batch BEFORE
        # appending batch replies, so peers in the same parallel batch will
        # still see each other's replies on the next turn (zero missed peers,
        # zero duplicate injection).
        pre_batch_turn_id = (
            self.context.turns[-1].turn_id if self.context.turns else 0
        )

        # Snapshot prompts before launching parallel tasks so agents in `both,`
        # see the exact same prior shared context and run concurrently.
        prompts: dict[str, str] = {}
        for name in valid_targets:
            prompts[name] = self.context.build_prompt(
                name,
                message,
                exclude_turn_ids=exclude_ids,
                instruction_override=overrides.get(name),
            )

        async def _invoke(name: str) -> AgentResponse:
            adapter = self.adapters[name]
            mem = self.context.ensure_agent(name)
            started = time.perf_counter()
            try:
                return await adapter.send_message(
                    prompts[name],
                    session_id=mem.native_session_id,
                    cwd=str(self.config.workspace),
                )
            except AdapterError as exc:
                return AgentResponse(
                    agent=name,
                    text="",
                    session_id=mem.native_session_id,
                    duration_seconds=time.perf_counter() - started,
                    ok=False,
                    error=exc.detail,
                )
            except Exception as exc:  # pragma: no cover - defensive guard
                return AgentResponse(
                    agent=name,
                    text="",
                    session_id=mem.native_session_id,
                    duration_seconds=time.perf_counter() - started,
                    ok=False,
                    error=str(exc),
                )

        responses = list(await asyncio.gather(*(_invoke(name) for name in valid_targets)))

        for resp in responses:
            if resp.ok:
                turn = self.context.add_turn(
                    resp.agent,
                    resp.text,
                    metadata={"duration_seconds": round(resp.duration_seconds, 3)},
                )
                synced_to = pre_batch_turn_id if len(valid_targets) > 1 else turn.turn_id
                self.context.mark_agent_synced(
                    resp.agent,
                    up_to_turn_id=synced_to,
                    native_session_id=resp.session_id,
                )

        self.save()
        return responses

    async def interrupt_all(self) -> None:
        await asyncio.gather(*(a.interrupt() for a in self.adapters.values()))

    def save(self) -> Path:
        record = SessionRecord(
            session_id=self.session_id,
            title=self.title,
            workspace=str(self.config.workspace),
            created_at=self.created_at,
            updated_at=datetime.now(timezone.utc).isoformat(),
            context=self.context.to_dict(),
            metadata={"agents": list(self.adapters.keys())},
        )
        return self.store.save(record)

    def resume(self, session_id: str) -> SessionRecord:
        record = self.store.load(session_id)
        self.session_id = record.session_id
        self.title = record.title
        self.created_at = record.created_at
        self.context = ContextManager.from_dict(
            record.context,
            max_shared_turns=self.config.max_shared_turns,
            max_context_chars=self.config.max_context_chars,
        )
        for name, adapter in self.adapters.items():
            mem = self.context.ensure_agent(name)
            adapter.resume_session(mem.native_session_id)
        return record

    def fork(self, new_title: str | None = None) -> str:
        """Branch the current conversation into a new independent session ID."""
        new_id = self._new_session_id()
        self.session_id = new_id
        self.title = new_title or f"Fork of {self.title}"
        self.created_at = datetime.now(timezone.utc).isoformat()
        # Reset native CLI session bindings so the forked branch cannot mutate
        # the parent branch's external thread.
        for name, adapter in self.adapters.items():
            mem = self.context.ensure_agent(name)
            mem.native_session_id = None
            mem.last_seen_turn_id = 0
            adapter.start_session()
        self.save()
        return new_id

    def export_markdown(self, output_path: Path) -> Path:
        self.save()
        record = self.store.load(self.session_id)
        return self.store.export_markdown(record, output_path)

    def list_sessions(self) -> list[SessionRecord]:
        return self.store.list_sessions()

    def clear(self) -> None:
        self.context.clear()
        for adapter in self.adapters.values():
            adapter.start_session()
        self.save()
