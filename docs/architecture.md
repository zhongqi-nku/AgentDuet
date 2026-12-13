# AgentDuet Architecture

## Design Goal

AgentDuet is a **lightweight, CLI-native multi-agent conversation harness**. Instead of building a full IDE or managing git worktrees (as platforms like Stably AI Orca do), AgentDuet focuses on:

1. **Adapter Abstraction**: Uniformly wrapping heterogeneous coding agent CLIs.
2. **Three-Layer Context Management**: Sharing discussion history across agents while preserving each agent's native session state without prompt duplication.
3. **Structured Multi-Agent Collaboration**: Parallel dispatch, fault isolation, and multi-round cross-critique debates.

## Module Map

```text
src/agentduet/
├── cli.py                 # Entry point, interactive REPL, one-shot subcommands
├── config.py              # DuetConfig and per-agent settings
├── adapters/
│   ├── base.py            # AgentAdapter ABC, AgentResponse, StreamEvent
│   ├── antigravity.py     # `agy -p --output-format json` + `--conversation`
│   ├── codex.py           # `codex exec --json` + `codex exec resume`
│   └── mock.py            # Deterministic mock adapter for `--demo` & tests
├── core/
│   ├── router.py          # Prefix/mention/slash-command routing
│   ├── context.py         # Three-layer ContextManager + compaction
│   ├── session.py         # Parallel execution, fault isolation, save/resume/fork
│   └── debate.py          # Multi-round Proposal -> Critique -> Rebuttal -> Synthesis
├── storage/
│   └── history.py         # Atomic JSON session store & Markdown export
└── ui/
    └── terminal.py        # Rich panels with ANSI fallback
```

## Three-Layer Context Model

```text
┌──────────────────────────────────────────────────────────┐
│ Layer 1: Shared Context                                  │
│  - Ordered ConversationTurns (user, gemini, codex, ...)  │
│  - Rolling compacted summary for long sessions           │
├────────────────────────────┬─────────────────────────────┤
│ Layer 2: Gemini Memory     │ Layer 3: Codex Memory       │
│  - native_session_id (agy) │  - native_session_id (cdx)  │
│  - last_seen_turn_id       │  - last_seen_turn_id        │
│  - role_prompt             │  - role_prompt              │
└────────────────────────────┴─────────────────────────────┘
```

When an agent already has a `native_session_id`, `ContextManager.build_prompt()` injects **only** unseen turns with `turn_id > last_seen_turn_id` and `speaker != agent`. This keeps prompts short and avoids re-feeding an agent its own past outputs.

## Upgrade Path to v0.2 Protocols

Because `SessionManager` and `DebateEngine` depend only on `AgentAdapter`:
- Replacing `agy -p` with `agy acp` (Agent Client Protocol over stdio) only requires a new adapter subclass.
- Replacing `codex exec --json` with `codex app-server` only requires a new adapter subclass.
