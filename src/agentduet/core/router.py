"""Conversation router for addressing individual agents, all agents, or slash commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re


class RouteKind(str, Enum):
    AGENT = "agent"
    COMMAND = "command"
    EMPTY = "empty"


@dataclass(slots=True)
class RouteDecision:
    """Parsed routing instruction from raw terminal input."""

    kind: RouteKind
    targets: list[str] = field(default_factory=list)
    message: str = ""
    command: str = ""
    args: list[str] = field(default_factory=list)
    explicit: bool = False


class ConversationRouter:
    """Route user input to `gemini`, `codex`, `both`, or slash commands.

    Supported addressing syntaxes (case-insensitive, supports ASCII & CJK punctuation):
    - `gemini, <msg>` / `gemini: <msg>` / `gemini，<msg>` / `@gemini <msg>`
    - `codex, <msg>`  / `codex: <msg>`  / `codex，<msg>`  / `@codex <msg>`
    - `both, <msg>`   / `all, <msg>`    / `@both <msg>`   / `@all <msg>`
    - `/debate [rounds] <topic>` and other slash commands
    - Unprefixed text routes to `default_target`.
    """

    _PREFIX_RE = re.compile(
        r"^\s*(?:@(?P<at>[a-zA-Z0-9_-]+)\s+|(?P<name>[a-zA-Z0-9_-]+)\s*[,，:：]\s*)(?P<body>.*)$",
        re.DOTALL,
    )

    def __init__(
        self,
        agent_names: list[str],
        *,
        default_target: str = "both",
        aliases: dict[str, str] | None = None,
    ) -> None:
        self.agent_names = [a.lower() for a in agent_names]
        self.default_target = default_target.lower()
        self.aliases = {
            "agy": "gemini",
            "antigravity": "gemini",
            "gem": "gemini",
            "cdx": "codex",
            "openai": "codex",
        }
        if aliases:
            self.aliases.update({k.lower(): v.lower() for k, v in aliases.items()})

    def resolve_target_token(self, token: str) -> list[str] | None:
        normalized = token.strip().lower()
        if normalized in ("both", "all"):
            return list(self.agent_names)
        mapped = self.aliases.get(normalized, normalized)
        if mapped in self.agent_names:
            return [mapped]
        return None

    def route(self, raw_input: str) -> RouteDecision:
        text = raw_input.strip()
        if not text:
            return RouteDecision(kind=RouteKind.EMPTY)

        if text.startswith("/"):
            return self._parse_command(text)

        match = self._PREFIX_RE.match(text)
        if match:
            token = match.group("at") or match.group("name") or ""
            targets = self.resolve_target_token(token)
            if targets is not None:
                body = (match.group("body") or "").strip()
                if not body:
                    return RouteDecision(kind=RouteKind.EMPTY)
                return RouteDecision(
                    kind=RouteKind.AGENT,
                    targets=targets,
                    message=body,
                    explicit=True,
                )

        default_targets = self.resolve_target_token(self.default_target) or list(
            self.agent_names
        )
        return RouteDecision(
            kind=RouteKind.AGENT,
            targets=default_targets,
            message=text,
            explicit=False,
        )

    @staticmethod
    def _parse_command(text: str) -> RouteDecision:
        parts = text[1:].split(maxsplit=1)
        cmd = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        args = rest.split() if rest else []
        return RouteDecision(
            kind=RouteKind.COMMAND,
            command=cmd,
            message=rest,
            args=args,
            explicit=True,
        )
