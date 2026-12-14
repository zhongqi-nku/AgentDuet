"""Shared Blackboard state model and resilient state-block parser for autonomous dialogues."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import re
from typing import Any


VALID_STATUSES = ("CONTINUE", "CONVERGED", "NEED_USER")

STATE_BLOCK_SCHEMA_HINT = """\
At the very end of your response, append a fenced `agentduet_state` JSON block to update the shared blackboard:
```agentduet_state
{
  "status": "CONTINUE" | "CONVERGED" | "NEED_USER",
  "agreed": ["locked decisions both agents agree on"],
  "open_issues": ["specific unresolved issues to debate next"],
  "draft_summary": "concise up-to-date summary of the current best solution",
  "user_question": null
}
```
Rules:
- Use `"CONVERGED"` ONLY when the goal is met and `open_issues` is empty.
- Use `"NEED_USER"` ONLY when a business/preference trade-off genuinely requires human input, and put the concise question in `user_question`.
- Keep `agreed` and `open_issues` concise (<= 6 short bullets each)."""


_FENCED_STATE_RE = re.compile(
    r"```(?:agentduet_state|json)\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)


@dataclass(slots=True)
class StateUpdate:
    """Parsed control update emitted by a speaking agent."""

    status: str = "CONTINUE"
    agreed: list[str] | None = None
    open_issues: list[str] | None = None
    draft_summary: str | None = None
    user_question: str | None = None
    parsed: bool = False


@dataclass(slots=True)
class SharedBlackboard:
    """Compact, structured shared working memory updated inline by each agent."""

    goal: str
    agreed: list[str] = field(default_factory=list)
    open_issues: list[str] = field(default_factory=list)
    draft_summary: str = ""
    user_decisions: list[str] = field(default_factory=list)
    deferred_user_questions: list[str] = field(default_factory=list)
    revision: int = 0

    def apply_update(self, update: StateUpdate) -> bool:
        """Apply a parsed agent state update; returns True if content changed."""
        if not update.parsed:
            return False

        changed = False
        if update.agreed is not None:
            merged = _dedup_strings(self.agreed + update.agreed)[:12]
            if merged != self.agreed:
                self.agreed = merged
                changed = True

        if update.open_issues is not None:
            cleaned = _dedup_strings(update.open_issues)[:10]
            if cleaned != self.open_issues:
                self.open_issues = cleaned
                changed = True

        if update.draft_summary is not None:
            draft = update.draft_summary.strip()
            if draft and draft != self.draft_summary:
                self.draft_summary = draft
                changed = True

        if changed:
            self.revision += 1
        return changed

    def record_user_decision(self, question: str, answer: str) -> None:
        entry = f"Q: {question.strip()} -> User decided: {answer.strip()}"
        self.user_decisions.append(entry)
        self.revision += 1

    def defer_user_question(self, agent: str, question: str) -> None:
        entry = f"[{agent.upper()}] {question.strip()}"
        if entry not in self.deferred_user_questions:
            self.deferred_user_questions.append(entry)

    def render_for_prompt(self) -> str:
        """Render a compact, fixed-budget snapshot for prompt injection."""
        lines = [
            f"### Shared Blackboard (rev {self.revision})",
            f"**Goal**: {self.goal}",
        ]
        if self.user_decisions:
            lines.append("**User Decisions (Binding)**:")
            lines.extend(f"- {d}" for d in self.user_decisions)
        if self.agreed:
            lines.append("**Agreed Decisions (Locked — do not re-debate)**:")
            lines.extend(f"- {item}" for item in self.agreed)
        else:
            lines.append("**Agreed Decisions**: (none yet)")
        if self.open_issues:
            lines.append("**Open Issues (Focus your response here)**:")
            lines.extend(f"- {item}" for item in self.open_issues)
        else:
            lines.append("**Open Issues**: (none)")
        if self.draft_summary:
            lines.append(f"**Current Draft**: {self.draft_summary}")
        return "\n".join(lines)

    def render_delta(
        self,
        *,
        seen_agreed: list[str],
        seen_open_issues: list[str],
        seen_draft: str,
        seen_user_decisions: list[str],
    ) -> str:
        """Render only what changed on the blackboard since this agent's last turn.

        Keeps follow-up prompts short and append-only for maximum KV cache reuse.
        """
        lines: list[str] = []
        new_decisions = [d for d in self.user_decisions if d not in seen_user_decisions]
        if new_decisions:
            lines.append("**New User Decisions (Binding)**:")
            lines.extend(f"- {d}" for d in new_decisions)

        new_agreed = [a for a in self.agreed if a not in seen_agreed]
        if new_agreed:
            lines.append("**Newly Locked Agreed Decisions**:")
            lines.extend(f"- {a}" for a in new_agreed)

        if self.open_issues != seen_open_issues:
            if self.open_issues:
                lines.append("**Current Open Issues**:")
                lines.extend(f"- {item}" for item in self.open_issues)
            else:
                lines.append("**Current Open Issues**: (none — ready to converge if satisfied)")

        if self.draft_summary and self.draft_summary != seen_draft:
            lines.append(f"**Updated Draft**: {self.draft_summary}")

        if not lines:
            return "(No blackboard changes since your last turn.)"
        return "### Blackboard Delta\n" + "\n".join(lines)

    def snapshot(self) -> tuple[list[str], list[str], str, list[str]]:
        """Capture immutable copies of fields for delta calculation."""
        return (
            list(self.agreed),
            list(self.open_issues),
            self.draft_summary,
            list(self.user_decisions),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_agent_state_block(raw_text: str) -> tuple[str, StateUpdate]:
    """Extract and strip the trailing `agentduet_state` JSON block from agent text.

    Returns `(clean_display_text, StateUpdate)`. Never raises on malformed output.
    """
    matches = list(_FENCED_STATE_RE.finditer(raw_text))
    if not matches:
        return raw_text.strip(), StateUpdate(parsed=False)

    # Prefer the last matching block (agents append state at the end).
    chosen = None
    parsed_obj: dict[str, Any] | None = None
    for match in reversed(matches):
        try:
            obj = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and (
            "status" in obj
            or "open_issues" in obj
            or "agreed" in obj
            or "draft_summary" in obj
        ):
            chosen = match
            parsed_obj = obj
            break

    if chosen is None or parsed_obj is None:
        return raw_text.strip(), StateUpdate(parsed=False)

    clean_text = (raw_text[: chosen.start()] + raw_text[chosen.end() :]).strip()

    raw_status = str(parsed_obj.get("status", "CONTINUE")).strip().upper()
    status = raw_status if raw_status in VALID_STATUSES else "CONTINUE"

    agreed = _coerce_str_list(parsed_obj.get("agreed"))
    open_issues = _coerce_str_list(parsed_obj.get("open_issues"))
    draft_raw = parsed_obj.get("draft_summary")
    draft_summary = str(draft_raw).strip() if isinstance(draft_raw, str) else None
    uq_raw = parsed_obj.get("user_question")
    user_question = (
        str(uq_raw).strip()
        if isinstance(uq_raw, str) and uq_raw.strip()
        else None
    )

    return clean_text, StateUpdate(
        status=status,
        agreed=agreed,
        open_issues=open_issues,
        draft_summary=draft_summary,
        user_question=user_question,
        parsed=True,
    )


def _coerce_str_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return None


def _dedup_strings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = " ".join(item.lower().split())
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out
