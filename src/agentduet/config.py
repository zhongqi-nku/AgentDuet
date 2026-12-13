"""Runtime configuration for AgentDuet."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path


@dataclass(slots=True)
class AgentSettings:
    """Configuration for a single CLI-backed coding agent."""

    name: str
    display_name: str
    provider: str
    command: str
    model: str | None = None
    extra_args: list[str] = field(default_factory=list)
    timeout_seconds: float = 180.0
    role_prompt: str = ""
    enabled: bool = True


@dataclass(slots=True)
class DuetConfig:
    """Top-level configuration for an AgentDuet session."""

    workspace: Path = field(default_factory=Path.cwd)
    data_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("AGENTDUET_HOME", Path.home() / ".agentduet")
        )
    )
    default_target: str = "both"
    max_shared_turns: int = 16
    max_context_chars: int = 16000
    demo_mode: bool = False
    agents: dict[str, AgentSettings] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace).resolve()
        self.data_dir = Path(self.data_dir).expanduser().resolve()
        if not self.agents:
            self.agents = default_agent_settings()

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"


def default_agent_settings() -> dict[str, AgentSettings]:
    """Return default configurations for Antigravity (Gemini) and Codex."""
    return {
        "gemini": AgentSettings(
            name="gemini",
            display_name="GEMINI (Antigravity CLI)",
            provider="antigravity",
            command=os.environ.get("AGENTDUET_AGY_BIN", "agy"),
            model=os.environ.get("AGENTDUET_GEMINI_MODEL") or None,
            timeout_seconds=float(os.environ.get("AGENTDUET_TIMEOUT", "180")),
            role_prompt=(
                "You are Gemini (via Antigravity CLI) collaborating in AgentDuet, "
                "a multi-agent terminal workspace. Be concise, technical, and constructive. "
                "When other agents' messages appear in shared context, engage with their "
                "specific claims directly."
            ),
        ),
        "codex": AgentSettings(
            name="codex",
            display_name="CODEX (Codex CLI)",
            provider="codex",
            command=os.environ.get("AGENTDUET_CODEX_BIN", "codex"),
            model=os.environ.get("AGENTDUET_CODEX_MODEL") or None,
            timeout_seconds=float(os.environ.get("AGENTDUET_TIMEOUT", "180")),
            role_prompt=(
                "You are Codex (via Codex CLI) collaborating in AgentDuet, "
                "a multi-agent terminal workspace. Focus on rigor, edge cases, and concrete "
                "engineering trade-offs. When other agents' messages appear in shared context, "
                "critique or build upon their exact points."
            ),
        ),
    }
