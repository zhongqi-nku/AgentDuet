"""Three-layer context manager: Shared Context + per-agent independent Memory."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class ConversationTurn:
    """One recorded message in the shared conversation transcript."""

    turn_id: int
    speaker: str  # "user" | "gemini" | "codex" | "coordinator" | ...
    content: str
    targets: list[str] = field(default_factory=list)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConversationTurn:
        return cls(
            turn_id=int(data["turn_id"]),
            speaker=str(data["speaker"]),
            content=str(data["content"]),
            targets=list(data.get("targets", [])),
            timestamp=str(data.get("timestamp", "")),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(slots=True)
class AgentMemory:
    """Independent per-agent session state and memory cursor."""

    agent: str
    role_prompt: str = ""
    native_session_id: str | None = None
    last_seen_turn_id: int = 0
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AgentMemory:
        return cls(
            agent=str(data["agent"]),
            role_prompt=str(data.get("role_prompt", "")),
            native_session_id=data.get("native_session_id"),
            last_seen_turn_id=int(data.get("last_seen_turn_id", 0)),
            summary=str(data.get("summary", "")),
        )


class ContextManager:
    """Manage a shared transcript alongside isolated per-agent memories.

    Key design properties:
    1. **Three-layer separation**:
       - Layer 1: Shared Context (all user prompts, agent replies, debate turns)
       - Layer 2/3: Per-agent Memory (independent native CLI session IDs, role
         prompts, historical summary, and a `last_seen_turn_id` cursor).
    2. **Zero context duplication**:
       - When an agent has an active native CLI session, only *unseen* shared
         turns (typically messages from the user or peer agents since this agent
         last responded) are injected as a compact delta block.
       - When an agent has no native session yet (or starts fresh), it receives
         the compacted summary + recent shared window.
    3. **Bounded context window**:
       - `compact()` folds older turns into a concise rolling summary when the
         transcript exceeds `max_shared_turns` or `max_context_chars`.
    """

    def __init__(
        self,
        agent_roles: dict[str, str] | None = None,
        *,
        max_shared_turns: int = 16,
        max_context_chars: int = 16000,
    ) -> None:
        self.max_shared_turns = max_shared_turns
        self.max_context_chars = max_context_chars
        self.turns: list[ConversationTurn] = []
        self.shared_summary: str = ""
        self.memories: dict[str, AgentMemory] = {}
        self._next_turn_id: int = 1

        for name, role in (agent_roles or {}).items():
            self.ensure_agent(name, role_prompt=role)

    def ensure_agent(self, agent: str, *, role_prompt: str = "") -> AgentMemory:
        if agent not in self.memories:
            self.memories[agent] = AgentMemory(agent=agent, role_prompt=role_prompt)
        elif role_prompt and not self.memories[agent].role_prompt:
            self.memories[agent].role_prompt = role_prompt
        return self.memories[agent]

    def add_turn(
        self,
        speaker: str,
        content: str,
        *,
        targets: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ConversationTurn:
        turn = ConversationTurn(
            turn_id=self._next_turn_id,
            speaker=speaker,
            content=content,
            targets=list(targets or []),
            metadata=dict(metadata or {}),
        )
        self._next_turn_id += 1
        self.turns.append(turn)
        self._maybe_auto_compact()
        return turn

    def mark_agent_synced(
        self,
        agent: str,
        *,
        up_to_turn_id: int,
        native_session_id: str | None = None,
    ) -> None:
        mem = self.ensure_agent(agent)
        if up_to_turn_id > mem.last_seen_turn_id:
            mem.last_seen_turn_id = up_to_turn_id
        if native_session_id:
            mem.native_session_id = native_session_id

    def build_prompt(
        self,
        agent: str,
        user_message: str,
        *,
        exclude_turn_ids: set[int] | None = None,
        instruction_override: str | None = None,
    ) -> str:
        """Assemble the prompt for `agent` without duplicating already-seen turns."""
        mem = self.ensure_agent(agent)
        excluded = exclude_turn_ids or set()
        has_native = bool(mem.native_session_id)

        if has_native:
            # Native CLI already holds turns <= last_seen_turn_id; only inject
            # unseen peer/shared turns so we never duplicate context.
            relevant = [
                t
                for t in self.turns
                if t.turn_id > mem.last_seen_turn_id
                and t.turn_id not in excluded
                and t.speaker != agent
            ]
        else:
            # Append-only prefix stability: do NOT slice with a per-turn rolling
            # window (which invalidates KV prompt cache every single turn).
            # Keep all uncompacted turns in exact order until chunked compact().
            relevant = [t for t in self.turns if t.turn_id not in excluded]

        sections: list[str] = []

        if not has_native and mem.role_prompt:
            sections.append(f"[Role]\n{mem.role_prompt}")

        if not has_native and (self.shared_summary or mem.summary):
            summary_parts = [p for p in (self.shared_summary, mem.summary) if p]
            sections.append("[Earlier Conversation Summary]\n" + "\n".join(summary_parts))

        if relevant:
            label = (
                "[New Shared Context Since Your Last Turn]"
                if has_native
                else "[Shared Conversation Context]"
            )
            lines = [
                f"- {t.speaker.upper()} (#{t.turn_id}): {t.content}"
                for t in relevant
            ]
            block = "\n".join(lines)
            if len(block) > self.max_context_chars:
                block = "...(truncated)...\n" + block[-self.max_context_chars :]
            sections.append(f"{label}\n{block}")

        if instruction_override:
            sections.append(f"[Task Instruction]\n{instruction_override}")

        sections.append(f"[Current Message For {agent.upper()}]\n{user_message}")
        return "\n\n".join(sections)

    def compact(self, keep_recent: int | None = None) -> int:
        """Compress older shared turns into `shared_summary`, keeping recent turns."""
        keep = max(4, keep_recent if keep_recent is not None else self.max_shared_turns // 2)
        if len(self.turns) <= keep:
            return 0
        older = self.turns[:-keep]
        self.turns = self.turns[-keep:]

        bullet_lines: list[str] = []
        for t in older:
            snippet = " ".join(t.content.split())
            if len(snippet) > 180:
                snippet = snippet[:177] + "..."
            bullet_lines.append(f"- #{t.turn_id} {t.speaker.upper()}: {snippet}")

        addition = "\n".join(bullet_lines)
        if self.shared_summary:
            combined = self.shared_summary + "\n" + addition
        else:
            combined = addition
        if len(combined) > self.max_context_chars // 2:
            combined = "...(older summary trimmed)...\n" + combined[-(self.max_context_chars // 2) :]
        self.shared_summary = combined
        return len(older)

    def _maybe_auto_compact(self) -> None:
        total_chars = sum(len(t.content) for t in self.turns)
        if len(self.turns) > self.max_shared_turns * 2 or total_chars > self.max_context_chars * 2:
            self.compact()

    def clear(self) -> None:
        self.turns.clear()
        self.shared_summary = ""
        for mem in self.memories.values():
            mem.native_session_id = None
            mem.last_seen_turn_id = 0
            mem.summary = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "next_turn_id": self._next_turn_id,
            "shared_summary": self.shared_summary,
            "turns": [t.to_dict() for t in self.turns],
            "memories": {k: v.to_dict() for k, v in self.memories.items()},
        }

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        max_shared_turns: int = 16,
        max_context_chars: int = 16000,
    ) -> ContextManager:
        mgr = cls(
            max_shared_turns=max_shared_turns,
            max_context_chars=max_context_chars,
        )
        mgr._next_turn_id = int(data.get("next_turn_id", 1))
        mgr.shared_summary = str(data.get("shared_summary", ""))
        mgr.turns = [ConversationTurn.from_dict(t) for t in data.get("turns", [])]
        mgr.memories = {
            k: AgentMemory.from_dict(v) for k, v in data.get("memories", {}).items()
        }
        return mgr
