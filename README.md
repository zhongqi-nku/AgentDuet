# AgentDuet

**A lightweight, CLI-native multi-agent conversation harness.**

AgentDuet brings multiple AI coding agents (Google Antigravity / Gemini, OpenAI Codex, and extensible third-party CLIs) into one terminal conversation—with **shared conversation context**, **independent native agent sessions**, **parallel dispatch**, and **structured multi-round debate**.

---

## Why AgentDuet?

Modern coding agents are powerful, but collaborating with more than one agent usually means juggling separate terminals and manually copy-pasting context back and forth.

Compared to full IDE/worktree orchestration platforms like [Stably AI Orca](https://github.com/stablyai/orca), **AgentDuet** focuses on a narrower, lightweight problem:

> **One terminal. Multiple coding agents. Shared context without re-authenticating or managing extra API keys.**

AgentDuet reuses your existing local CLI authentication (`agy`, `codex`) and adds a clean orchestration harness on top.

---

## Features (v0.1.0)

- **Unified CLI & Interactive REPL**: Address `gemini, ...`, `codex, ...`, or `both, ...` (plus `@gemini` / Chinese punctuation `gemini，...`) from one terminal.
- **Three-Layer Context Manager**: Shared conversation transcript paired with independent per-agent native CLI session IDs (`--conversation` / `codex exec resume`) and delta synchronization to avoid context duplication.
- **True Parallel Execution & Fault Isolation**: `both,` and `/debate` run agents concurrently via `asyncio.gather`; if one CLI times out or fails auth, the other still returns cleanly.
- **Structured Multi-Round Debate Engine**: `/debate 3 <topic>` runs independent proposals → cross-critique (explicitly referencing peer claims) → rebuttal & convergence → coordinator synthesis report.
- **Persistent Sessions**: Save, list, resume, fork/branch, compact, and export transcripts to Markdown.
- **Zero-Auth Demo & Mock-CLI Test Suite**: Try the full workflow immediately with `agentduet --demo`, and run `pytest` without paid accounts.

---

## Supported Agents

| Agent | Integration | Status |
| :--- | :--- | :--- |
| Google Antigravity (Gemini) | `agy -p --output-format json` (`--conversation` resume) | Implemented (v0.1) |
| OpenAI Codex | `codex exec --json` (`codex exec resume`) | Implemented (v0.1) |
| Antigravity ACP (`agy acp`) | Agent Client Protocol (stdio persistent server) | Planned (v0.2) |
| Codex App Server | `codex app-server` (persistent threads & streaming) | Planned (v0.2) |
| Claude Code / Gemini CLI | Extensible `AgentAdapter` | Planned |

---

## Quick Start

```bash
git clone https://github.com/YOUR_USERNAME/AgentDuet.git
cd AgentDuet
pip install -e ".[tui,dev]"
```

Verify your installed CLIs:

```bash
agentduet doctor
```

Launch an interactive session (or try `--demo` with zero setup):

```bash
agentduet
# or offline demo mode:
agentduet --demo
```

### Interactive Usage

```text
you> gemini, Explain how finite-time gain bounds autoregressive error propagation.
you> codex, Critically review Gemini's argument and point out nonlinear failure modes.
you> gemini, Respond to Codex's critique and propose a concrete experiment.
you> both, Summarize a minimal verification plan we both agree on.
you> /debate 3 How to stabilize autoregressive video generation?
```

### One-Shot CLI Commands

```bash
# Ask a single agent or both in parallel
agentduet ask gemini "Explain this module's concurrency model"
agentduet ask codex "Review edge cases in session persistence"
agentduet ask both "Compare two caching strategies for streaming inference"

# Run a 3-round structured debate directly from the shell
agentduet debate --rounds 3 "How to design a low-latency video streaming buffer?"

# Manage saved sessions
agentduet sessions
agentduet --session <session_id>
```

---

## Architecture

AgentDuet is organized into four decoupled layers:

1. **Adapters (`src/agentduet/adapters/`)**: Unified `AgentAdapter` interface isolating CLI invocation, JSON/NDJSON parsing, timeouts, and process interruption.
2. **Router (`src/agentduet/core/router.py`)**: Parses `gemini,`, `codex,`, `both,`, `@mentions`, and `/commands`.
3. **Three-Layer Context Manager (`src/agentduet/core/context.py`)**: Maintains the shared transcript alongside per-agent native session cursors (`last_seen_turn_id`) and rolling compaction.
4. **Debate & Session Engines (`src/agentduet/core/debate.py`, `session.py`)**: Coordinates parallel turns, cross-critique rounds, fault isolation, and atomic JSON/Markdown persistence.

See [docs/architecture.md](docs/architecture.md) and [docs/development.md](docs/development.md) for details.

---

## Testing

```bash
pytest -q
```

All tests use deterministic mock adapters and local mock CLI executables—no live API keys or paid accounts are required.

---

## Roadmap

- [x] Unified `AgentAdapter` abstraction (`AntigravityAdapter`, `CodexAdapter`, `MockAdapter`)
- [x] Single-agent and parallel multi-agent routing (`gemini,`, `codex,`, `both,`)
- [x] Three-layer shared context with delta injection and compaction
- [x] Persistent session save, resume, fork, and Markdown export
- [x] Structured multi-round Debate Engine (`/debate`)
- [x] Automated mock-CLI test suite & GitHub Actions CI
- [ ] Persistent ACP (`agy acp`) and `codex app-server` protocol adapters (v0.2)
- [ ] Full-screen Textual TUI with live token streaming (v0.2)
- [ ] Additional adapters (Claude Code, Gemini CLI, Orca bridge)

---

## License

MIT License — see [LICENSE](LICENSE).
