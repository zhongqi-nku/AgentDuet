"""Agent adapters bridging external coding agent CLIs to AgentDuet."""

from .antigravity import AntigravityAdapter
from .base import (
    AdapterError,
    AdapterHealth,
    AdapterTimeoutError,
    AgentAdapter,
    AgentResponse,
    StreamEvent,
)
from .codex import CodexAdapter
from .mock import MockAdapter

__all__ = [
    "AdapterError",
    "AdapterHealth",
    "AdapterTimeoutError",
    "AgentAdapter",
    "AgentResponse",
    "AntigravityAdapter",
    "CodexAdapter",
    "MockAdapter",
    "StreamEvent",
]
