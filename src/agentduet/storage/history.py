"""Atomic JSON persistence and Markdown export for AgentDuet sessions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class SessionRecord:
    """Serializable snapshot of an AgentDuet session."""

    session_id: str
    title: str
    workspace: str
    created_at: str
    updated_at: str
    context: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "workspace": self.workspace,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "context": self.context,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionRecord:
        return cls(
            session_id=str(data["session_id"]),
            title=str(data.get("title", data["session_id"])),
            workspace=str(data.get("workspace", "")),
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
            context=dict(data.get("context", {})),
            metadata=dict(data.get("metadata", {})),
        )


class SessionStore:
    """File-backed JSON store for sessions under `~/.agentduet/sessions`."""

    def __init__(self, sessions_dir: Path) -> None:
        self.sessions_dir = Path(sessions_dir)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        safe = "".join(c for c in session_id if c.isalnum() or c in ("-", "_"))
        if not safe:
            raise ValueError(f"Invalid session_id: {session_id!r}")
        return self.sessions_dir / f"{safe}.json"

    def save(self, record: SessionRecord) -> Path:
        record.updated_at = datetime.now(timezone.utc).isoformat()
        target = self._path(record.session_id)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(record.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(target)
        return target

    def load(self, session_id: str) -> SessionRecord:
        target = self._path(session_id)
        if not target.is_file():
            raise FileNotFoundError(f"Session '{session_id}' not found")
        data = json.loads(target.read_text(encoding="utf-8"))
        return SessionRecord.from_dict(data)

    def list_sessions(self) -> list[SessionRecord]:
        records: list[SessionRecord] = []
        for path in sorted(self.sessions_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                records.append(SessionRecord.from_dict(data))
            except (OSError, ValueError, KeyError):
                continue
        records.sort(key=lambda r: r.updated_at, reverse=True)
        return records

    def export_markdown(self, record: SessionRecord, output_path: Path) -> Path:
        lines = [
            f"# AgentDuet Session: {record.title}",
            "",
            f"- **Session ID**: `{record.session_id}`",
            f"- **Workspace**: `{record.workspace}`",
            f"- **Created**: {record.created_at}",
            f"- **Updated**: {record.updated_at}",
            "",
        ]
        summary = record.context.get("shared_summary", "")
        if summary:
            lines.extend(["## Compacted Summary", "", summary, ""])

        lines.extend(["## Transcript", ""])
        for turn in record.context.get("turns", []):
            speaker = str(turn.get("speaker", "unknown")).upper()
            tid = turn.get("turn_id", "?")
            ts = turn.get("timestamp", "")
            content = str(turn.get("content", ""))
            lines.append(f"### #{tid} {speaker} ({ts})")
            lines.append("")
            lines.append(content)
            lines.append("")

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("\n".join(lines), encoding="utf-8")
        return output_path
