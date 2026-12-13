"""Subprocess adapter tests using local mock CLI executables (no API keys needed)."""

import asyncio
import json
from pathlib import Path
import stat
import sys

import pytest

from agentduet.adapters import (
    AdapterError,
    AdapterTimeoutError,
    AntigravityAdapter,
    CodexAdapter,
)


def _write_exec(path: Path, body: str) -> str:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_antigravity_adapter_json_and_resume(tmp_path: Path):
    cli = _write_exec(
        tmp_path / "fake_agy.py",
        """
import json, sys
args = sys.argv[1:]
conv = args[args.index("--conversation") + 1] if "--conversation" in args else "agy-conv-001"
prompt = args[args.index("-p") + 1]
print(json.dumps({"conversation_id": conv, "response": f"AGY_OK:{prompt[:40]}", "resumed": "--conversation" in args}))
""",
    )
    adapter = AntigravityAdapter(command=cli, timeout_seconds=5.0)

    r1 = asyncio.run(adapter.send_message("hello world"))
    assert r1.ok is True
    assert r1.session_id == "agy-conv-001"
    assert "AGY_OK:hello world" in r1.text
    assert r1.metadata.get("resumed") is False

    r2 = asyncio.run(adapter.send_message("follow up"))
    assert r2.session_id == "agy-conv-001"
    assert r2.metadata.get("resumed") is True


def test_codex_adapter_ndjson_and_resume(tmp_path: Path):
    cli = _write_exec(
        tmp_path / "fake_codex.py",
        """
import json, sys
args = sys.argv[1:]
resumed = "resume" in args
tid = args[args.index("resume") + 1] if resumed else "thread-999"
prompt = args[-1]
print(json.dumps({"type": "thread.started", "thread_id": tid}))
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": f"CODEX_OK(resumed={resumed}):{prompt[:40]}"}}))
""",
    )
    adapter = CodexAdapter(command=cli, timeout_seconds=5.0)

    r1 = asyncio.run(adapter.send_message("review patch"))
    assert r1.ok is True
    assert r1.session_id == "thread-999"
    assert "CODEX_OK(resumed=False):review patch" in r1.text

    r2 = asyncio.run(adapter.send_message("second turn"))
    assert r2.session_id == "thread-999"
    assert "CODEX_OK(resumed=True):second turn" in r2.text


def test_adapter_timeout_and_failure(tmp_path: Path):
    slow_cli = _write_exec(
        tmp_path / "slow_agy.py",
        "import time; time.sleep(2.0)",
    )
    adapter = AntigravityAdapter(command=slow_cli, timeout_seconds=0.15)
    with pytest.raises(AdapterTimeoutError):
        asyncio.run(adapter.send_message("hi"))

    fail_cli = _write_exec(
        tmp_path / "fail_codex.py",
        'import sys; sys.stderr.write("authentication expired\\n"); sys.exit(1)',
    )
    codex = CodexAdapter(command=fail_cli, timeout_seconds=5.0)
    with pytest.raises(AdapterError) as exc_info:
        asyncio.run(codex.send_message("hi"))
    assert "authentication expired" in str(exc_info.value)
