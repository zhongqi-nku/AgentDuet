# Development Guide

## Local Setup

```bash
pip install -e ".[tui,dev]"
pytest -q
```

## Adding a New Agent Adapter

1. Create a new file under `src/agentduet/adapters/` subclassing `AgentAdapter`.
2. Implement `send_message(...)` and `interrupt()` (and optionally `stream_response(...)`).
3. Register the provider in `src/agentduet/config.py` and `build_adapters()` in `src/agentduet/cli.py`.
4. Add mock-CLI subprocess tests in `tests/test_adapters.py` so CI can test your adapter without live credentials.

## Environment Variables

- `AGENTDUET_HOME`: Custom directory for persisted sessions (default: `~/.agentduet`).
- `AGENTDUET_AGY_BIN`: Path to `agy` binary (default: `agy`).
- `AGENTDUET_CODEX_BIN`: Path to `codex` binary (default: `codex`).
- `AGENTDUET_GEMINI_MODEL`: Optional `--model` override passed to `agy`.
- `AGENTDUET_CODEX_MODEL`: Optional `-c model="..."` override passed to `codex`.
- `AGENTDUET_TIMEOUT`: Per-turn CLI timeout in seconds (default: `180`).
