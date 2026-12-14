"""CLI entry point for AgentDuet (`agentduet`)."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

from . import __version__
from .adapters import (
    AgentAdapter,
    AntigravityAdapter,
    CodexAdapter,
    MockAdapter,
)
from .config import DuetConfig
from .core import (
    AutonomousDialogueEngine,
    ConversationRouter,
    DebateEngine,
    RouteKind,
    SessionManager,
)
from .ui import TerminalUI

try:
    from prompt_toolkit import PromptSession as _PromptSession

    _HAS_PROMPT_TOOLKIT = True
except ImportError:  # pragma: no cover - fallback when prompt_toolkit not installed
    _PromptSession = None
    _HAS_PROMPT_TOOLKIT = False


def build_adapters(config: DuetConfig) -> dict[str, AgentAdapter]:
    """Instantiate configured adapters (or deterministic mocks in `--demo` mode)."""
    adapters: dict[str, AgentAdapter] = {}
    for name, settings in config.agents.items():
        if not settings.enabled:
            continue
        if config.demo_mode:
            persona = (
                "Architecture & Theory" if name == "gemini" else "Systems & Edge-Cases"
            )
            adapters[name] = MockAdapter(
                name=name,
                display_name=f"{settings.display_name} [Demo]",
                delay_seconds=0.15,
                persona=persona,
            )
            continue

        if settings.provider == "antigravity":
            adapters[name] = AntigravityAdapter(
                name=name,
                display_name=settings.display_name,
                command=settings.command,
                model=settings.model,
                extra_args=settings.extra_args,
                timeout_seconds=settings.timeout_seconds,
            )
        elif settings.provider == "codex":
            adapters[name] = CodexAdapter(
                name=name,
                display_name=settings.display_name,
                command=settings.command,
                model=settings.model,
                extra_args=settings.extra_args,
                timeout_seconds=settings.timeout_seconds,
            )
        else:
            raise ValueError(f"Unsupported agent provider: {settings.provider}")
    return adapters


def _parse_debate_args(args: list[str], fallback_rounds: int = 3) -> tuple[int, str]:
    if not args:
        return fallback_rounds, ""
    if args[0].isdigit():
        rounds = max(1, min(10, int(args[0])))
        topic = " ".join(args[1:]).strip()
        return rounds, topic
    return fallback_rounds, " ".join(args).strip()


def _parse_auto_args(
    args: list[str],
    *,
    default_turns: int = 6,
    default_mode: str = "unattended",
) -> tuple[str, int, str]:
    """Parse `/auto [--interactive|-i|--unattended|-u] [max_turns] <goal>`."""
    mode = default_mode
    max_turns = default_turns
    remaining = list(args)

    while remaining:
        head = remaining[0]
        if head in ("--interactive", "-i"):
            mode = "interactive"
            remaining.pop(0)
        elif head in ("--unattended", "-u"):
            mode = "unattended"
            remaining.pop(0)
        elif head.isdigit():
            max_turns = max(2, min(20, int(head)))
            remaining.pop(0)
        else:
            break

    return mode, max_turns, " ".join(remaining).strip()


async def _run_interactive(
    session: SessionManager,
    router: ConversationRouter,
    ui: TerminalUI,
    *,
    demo_mode: bool,
) -> int:
    display_names = {k: v.display_name for k, v in session.adapters.items()}
    debate_engine = DebateEngine(session)
    auto_engine = AutonomousDialogueEngine(session)
    pt_session = _PromptSession() if (_HAS_PROMPT_TOOLKIT and sys.stdin.isatty()) else None
    ui.banner(
        session_id=session.session_id,
        workspace=str(session.config.workspace),
        agents=list(session.adapters.keys()),
        demo_mode=demo_mode,
    )

    while True:
        try:
            if pt_session is not None:
                raw = await pt_session.prompt_async("\nyou> ")
            else:
                raw = await asyncio.to_thread(input, "\nyou> ")
        except EOFError:
            session.save()
            ui.info("Session saved. Goodbye.")
            return 0
        except KeyboardInterrupt:
            ui.info("\nInterrupted. Type /quit to exit or continue typing.")
            continue

        decision = router.route(raw)
        if decision.kind == RouteKind.EMPTY:
            continue

        # Friendly guard: catch users typing `auto -u ...` or `debate 3 ...` without `/`
        if (
            decision.kind == RouteKind.AGENT
            and not decision.explicit
            and decision.message.lower().startswith(("auto -u", "auto -i", "auto --", "debate "))
        ):
            decision = router.route("/" + decision.message)
            ui.info(f"(Tip: slash commands start with '/'; running /{decision.command} ...)")

        if decision.kind == RouteKind.COMMAND:
            cmd = decision.command
            if cmd in ("quit", "exit", "q"):
                session.save()
                ui.info(f"Saved session {session.session_id}. Goodbye.")
                return 0
            if cmd in ("help", "h", "?"):
                ui.show_help()
                continue
            if cmd == "agents":
                ui.show_health(a.health_check() for a in session.adapters.values())
                for name, mem in session.context.memories.items():
                    ui.info(
                        f"  {name}: native_session={mem.native_session_id or 'none'}, "
                        f"last_seen_turn=#{mem.last_seen_turn_id}"
                    )
                continue
            if cmd == "history":
                ui.show_history(session.context.turns)
                continue
            if cmd == "compact":
                folded = session.context.compact()
                session.save()
                ui.info(f"Compacted {folded} older turns into rolling summary.")
                continue
            if cmd == "sessions":
                ui.show_sessions(session.list_sessions(), active_id=session.session_id)
                continue
            if cmd == "resume":
                if not decision.args:
                    ui.error("Usage: /resume <session_id>")
                    continue
                try:
                    rec = session.resume(decision.args[0])
                    ui.info(
                        f"Resumed session {rec.session_id} ({len(session.context.turns)} turns)."
                    )
                except FileNotFoundError as exc:
                    ui.error(str(exc))
                continue
            if cmd == "fork":
                title = decision.message or None
                new_id = session.fork(title)
                ui.info(f"Forked into new session: {new_id}")
                continue
            if cmd == "export":
                if not decision.args:
                    ui.error("Usage: /export <output.md>")
                    continue
                out = session.export_markdown(Path(decision.args[0]))
                ui.info(f"Exported transcript to {out}")
                continue
            if cmd == "clear":
                session.clear()
                ui.info("Cleared conversation context and reset native agent sessions.")
                continue
            if cmd == "default":
                if not decision.args or router.resolve_target_token(decision.args[0]) is None:
                    ui.error("Usage: /default gemini|codex|both")
                    continue
                router.default_target = decision.args[0].lower()
                ui.info(f"Default target switched to: {router.default_target.upper()}")
                continue
            if cmd == "auto":
                mode, max_turns, goal = _parse_auto_args(decision.args)
                if not goal:
                    ui.error("Usage: /auto [-i|-u] [max_turns] <goal>")
                    continue

                async def _ask_user(speaker: str, question: str) -> str:
                    ui.info(f"\n[{speaker.upper()} asks you]: {question}")
                    return await asyncio.to_thread(input, "your decision (Enter to defer)> ")

                def _on_auto_turn(turn, bb) -> None:
                    ui.show_response(turn.response, display_name=display_names.get(turn.speaker))
                    ui.show_blackboard(turn, bb)

                try:
                    report = await auto_engine.run(
                        goal,
                        max_turns=max_turns,
                        mode=mode,
                        on_turn_start=ui.show_autonomous_turn_header,
                        on_turn_complete=_on_auto_turn,
                        on_need_user=_ask_user if mode == "interactive" else None,
                    )
                    ui.show_autonomous_report(report)
                except KeyboardInterrupt:
                    await session.interrupt_all()
                    ui.info("Autonomous dialogue interrupted.")
                continue
            if cmd == "debate":
                rounds, topic = _parse_debate_args(decision.args)
                if not topic:
                    ui.error("Usage: /debate [rounds] <topic>")
                    continue
                try:
                    report = await debate_engine.run(
                        topic,
                        rounds=rounds,
                        on_round_start=ui.show_debate_round_header,
                        on_round_complete=lambda rnd: ui.show_debate_round(
                            rnd, display_names=display_names
                        ),
                    )
                    ui.show_debate_synthesis(report)
                except KeyboardInterrupt:
                    await session.interrupt_all()
                    ui.info("Debate interrupted.")
                continue

            ui.error(f"Unknown command: /{cmd}. Type /help for available commands.")
            continue

        # Agent turn (single or parallel).
        target_label = ", ".join(t.upper() for t in decision.targets)
        ui.info(f"Dispatching to {target_label}...")
        try:
            responses = await session.ask(decision.targets, decision.message)
        except KeyboardInterrupt:
            await session.interrupt_all()
            ui.info("Active agent request cancelled.")
            continue

        for resp in responses:
            ui.show_response(resp, display_name=display_names.get(resp.agent))


def _read_prompt_if_missing(parts: list[str], *, label: str) -> str:
    """Use inline CLI text if provided, else read from piped stdin or interactive prompt."""
    inline = " ".join(parts).strip()
    if inline:
        return inline
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    print(f"请输入{label}（支持超长文本与多行粘贴，连续按两次回车开始执行）：", flush=True)
    pt_session = _PromptSession() if _HAS_PROMPT_TOOLKIT else None
    lines: list[str] = []
    while True:
        try:
            prompt_str = "> " if not lines else "  "
            line = pt_session.prompt(prompt_str) if pt_session is not None else input(prompt_str)
        except EOFError:
            break
        if line == "" and lines:
            break
        if line or lines:
            lines.append(line)
    return "\n".join(lines).strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentduet",
        description="AgentDuet: A lightweight, CLI-native multi-agent conversation harness.",
    )
    parser.add_argument("--version", action="version", version=f"agentduet {__version__}")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path.cwd(),
        help="Working directory passed to coding agent CLIs (default: cwd).",
    )
    parser.add_argument(
        "--session",
        type=str,
        default=None,
        help="Resume an existing session ID.",
    )
    parser.add_argument(
        "--default",
        dest="default_target",
        default="both",
        choices=("both", "gemini", "codex"),
        help="Default target when no prefix is given (default: both).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run with built-in mock agents (no external CLI auth required).",
    )
    parser.add_argument(
        "--plain",
        action="store_true",
        help="Disable Rich panels and use plain terminal output.",
    )

    sub = parser.add_subparsers(dest="subcommand")

    ask_p = sub.add_parser("ask", help="Send a one-shot prompt to gemini, codex, or both.")
    ask_p.add_argument("target", help="Target agent: gemini | codex | both")
    ask_p.add_argument("prompt", nargs="*", help="Prompt text (optional; prompts interactively if omitted).")

    debate_p = sub.add_parser("debate", help="Run a structured multi-agent debate.")
    debate_p.add_argument("--rounds", type=int, default=3, help="Number of rounds (default: 3).")
    debate_p.add_argument("topic", nargs="*", help="Debate topic (optional; prompts interactively if omitted).")

    auto_p = sub.add_parser(
        "auto",
        help="Run an autonomous goal-driven agent-to-agent dialogue until convergence.",
    )
    auto_p.add_argument(
        "--mode",
        choices=("unattended", "interactive"),
        default="unattended",
        help="unattended (never pause) or interactive (ask user on NEED_USER).",
    )
    auto_p.add_argument(
        "--max-turns",
        type=int,
        default=6,
        help="Maximum turn budget before circuit-breaking (default: 6).",
    )
    auto_p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional Markdown file path to write the final converged conclusion.",
    )
    auto_p.add_argument(
        "goal",
        nargs="*",
        help="Target goal / acceptance criteria (optional; prompts interactively if omitted).",
    )

    sub.add_parser("sessions", help="List saved sessions.")
    sub.add_parser("doctor", help="Check availability of backing agent CLIs.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config = DuetConfig(
        workspace=args.workspace,
        default_target=args.default_target,
        demo_mode=args.demo,
    )
    adapters = build_adapters(config)
    ui = TerminalUI(use_rich=not args.plain)
    session = SessionManager(config, adapters)
    router = ConversationRouter(
        list(adapters.keys()), default_target=config.default_target
    )

    if args.session:
        try:
            session.resume(args.session)
        except FileNotFoundError as exc:
            ui.error(str(exc))
            return 1

    if args.subcommand == "doctor":
        ui.show_health(a.health_check() for a in adapters.values())
        return 0

    if args.subcommand == "sessions":
        ui.show_sessions(session.list_sessions(), active_id=args.session)
        return 0

    if args.subcommand == "ask":
        targets = router.resolve_target_token(args.target)
        if not targets:
            ui.error(f"Unknown target '{args.target}'. Choose gemini, codex, or both.")
            return 2
        prompt = _read_prompt_if_missing(args.prompt, label="提问内容")
        if not prompt:
            ui.error("No prompt provided.")
            return 2
        responses = asyncio.run(session.ask(targets, prompt))
        display_names = {k: v.display_name for k, v in adapters.items()}
        for resp in responses:
            ui.show_response(resp, display_name=display_names.get(resp.agent))
        return 0 if all(r.ok for r in responses) else 1

    if args.subcommand == "auto":
        goal = _read_prompt_if_missing(args.goal, label="你的目标与需求")
        if not goal:
            ui.error("No goal provided.")
            return 2
        display_names = {k: v.display_name for k, v in adapters.items()}
        engine = AutonomousDialogueEngine(session)

        async def _cli_ask_user(speaker: str, question: str) -> str:
            ui.info(f"\n[{speaker.upper()} asks you]: {question}")
            return await asyncio.to_thread(input, "your decision (Enter to defer)> ")

        def _on_auto_turn(turn, bb) -> None:
            ui.show_response(turn.response, display_name=display_names.get(turn.speaker))
            ui.show_blackboard(turn, bb)

        report = asyncio.run(
            engine.run(
                goal,
                max_turns=args.max_turns,
                mode=args.mode,
                on_turn_start=ui.show_autonomous_turn_header,
                on_turn_complete=_on_auto_turn,
                on_need_user=_cli_ask_user if args.mode == "interactive" else None,
                output_path=args.output,
            )
        )
        ui.show_autonomous_report(report)
        if args.output:
            ui.info(f"Saved conclusion to {args.output}")
        return 0 if report.stop_reason != "failed" else 1

    if args.subcommand == "debate":
        topic = _read_prompt_if_missing(args.topic, label="辩论议题")
        if not topic:
            ui.error("No debate topic provided.")
            return 2
        display_names = {k: v.display_name for k, v in adapters.items()}
        engine = DebateEngine(session)
        report = asyncio.run(
            engine.run(
                topic,
                rounds=args.rounds,
                on_round_start=ui.show_debate_round_header,
                on_round_complete=lambda rnd: ui.show_debate_round(
                    rnd, display_names=display_names
                ),
            )
        )
        ui.show_debate_synthesis(report)
        return 0

    return asyncio.run(
        _run_interactive(session, router, ui, demo_mode=config.demo_mode)
    )


if __name__ == "__main__":
    sys.exit(main())
