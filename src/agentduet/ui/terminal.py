"""Terminal rendering with optional `rich` enhancement and ANSI fallback."""

from __future__ import annotations

from typing import Iterable

from ..adapters.base import AdapterHealth, AgentResponse
from ..core.autonomous import AutonomousReport, AutonomousTurn
from ..core.blackboard import SharedBlackboard
from ..core.context import ConversationTurn
from ..core.debate import DebateReport, DebateRound
from ..storage.history import SessionRecord

try:
    from rich.console import Console
    from rich.markdown import Markdown
    from rich.panel import Panel
    from rich.table import Table

    _HAS_RICH = True
except ImportError:  # pragma: no cover - fallback path
    _HAS_RICH = False


_AGENT_COLORS = {
    "gemini": "cyan",
    "codex": "green",
    "coordinator": "magenta",
    "user": "yellow",
}


class TerminalUI:
    """Clean CLI-native renderer for multi-agent conversations."""

    def __init__(self, *, use_rich: bool = True) -> None:
        self._rich = bool(use_rich and _HAS_RICH)
        self._console = Console() if self._rich else None

    def banner(
        self,
        *,
        session_id: str,
        workspace: str,
        agents: list[str],
        demo_mode: bool = False,
    ) -> None:
        mode_tag = " [DEMO MODE]" if demo_mode else ""
        header = f"AgentDuet{mode_tag}  ·  Session {session_id}"
        body = (
            f"Workspace: {workspace}\n"
            f"Agents:    {', '.join(a.upper() for a in agents)}\n"
            "Routing:   gemini, <msg>  |  codex, <msg>  |  both, <msg>\n"
            "Commands:  /auto [opts] <goal>  |  /debate [rounds] <topic>  |  /sessions  |  /help"
        )
        if self._rich and self._console:
            self._console.print(
                Panel(body, title=f"[bold]{header}[/bold]", border_style="bright_blue")
            )
        else:
            print("=" * 72)
            print(header)
            print("-" * 72)
            print(body)
            print("=" * 72)

    def info(self, message: str) -> None:
        if self._rich and self._console:
            self._console.print(f"[dim]{message}[/dim]")
        else:
            print(message)

    def error(self, message: str) -> None:
        if self._rich and self._console:
            self._console.print(f"[bold red]Error:[/bold red] {message}")
        else:
            print(f"Error: {message}")

    def show_response(self, response: AgentResponse, *, display_name: str | None = None) -> None:
        label = display_name or response.agent.upper()
        timing = f"{response.duration_seconds:.2f}s"
        sid_hint = f" · {response.session_id[:12]}" if response.session_id else ""
        cache_hint = ""
        if response.cache_hit_rate is not None:
            pct = int(round(response.cache_hit_rate * 100))
            cache_hint = f" · cache {pct}%"
        title = f"{label}  ({timing}{sid_hint}{cache_hint})"

        if not response.ok:
            if self._rich and self._console:
                self._console.print(
                    Panel(
                        response.error or "Unknown error",
                        title=f"[bold red]{title} [FAILED][/bold red]",
                        border_style="red",
                    )
                )
            else:
                print(f"\n[{title} FAILED]\n{response.error}\n")
            return

        color = _AGENT_COLORS.get(response.agent.lower(), "white")
        if self._rich and self._console:
            self._console.print(
                Panel(
                    Markdown(response.text or "(empty response)"),
                    title=f"[bold {color}]{title}[/bold {color}]",
                    border_style=color,
                )
            )
        else:
            print(f"\n--- {title} ---")
            print(response.text or "(empty response)")
            print("-" * 40)

    def show_debate_round_header(self, round_number: int, phase: str) -> None:
        title = f"Debate Round {round_number} · {phase.upper()}"
        if self._rich and self._console:
            self._console.rule(f"[bold magenta]{title}[/bold magenta]")
        else:
            print(f"\n=== {title} ===")

    def show_debate_round(
        self,
        debate_round: DebateRound,
        *,
        display_names: dict[str, str] | None = None,
    ) -> None:
        names = display_names or {}
        for resp in debate_round.responses:
            self.show_response(resp, display_name=names.get(resp.agent))

    def show_debate_synthesis(self, report: DebateReport) -> None:
        if self._rich and self._console:
            self._console.print(
                Panel(
                    Markdown(report.synthesis),
                    title="[bold magenta]COORDINATOR · DEBATE SYNTHESIS[/bold magenta]",
                    border_style="magenta",
                )
            )
        else:
            print("\n=== COORDINATOR · DEBATE SYNTHESIS ===")
            print(report.synthesis)
            print("=" * 40)

    def show_autonomous_turn_header(self, turn_number: int, speaker: str, role: str) -> None:
        title = f"Autonomous Turn {turn_number} · {speaker.upper()} ({role})"
        if self._rich and self._console:
            self._console.rule(f"[bold blue]{title}[/bold blue]")
        else:
            print(f"\n=== {title} ===")

    def show_blackboard(self, turn: AutonomousTurn, blackboard: SharedBlackboard) -> None:
        status = turn.state_update.status
        body = (
            f"Status: {status}  ·  Agreed: {len(blackboard.agreed)}  ·  "
            f"Open Issues: {len(blackboard.open_issues)}  ·  Rev: {blackboard.revision}"
        )
        if blackboard.open_issues:
            body += "\nOpen: " + " | ".join(blackboard.open_issues[:3])
        if self._rich and self._console:
            self._console.print(
                Panel(body, title="[dim]Shared Blackboard[/dim]", border_style="dim")
            )
        else:
            print(f"[Blackboard] {body}")

    def show_autonomous_report(self, report: AutonomousReport) -> None:
        title = f"AUTONOMOUS CONCLUSION ({report.stop_reason.upper()} · {report.mode})"
        if self._rich and self._console:
            self._console.print(
                Panel(
                    Markdown(report.final_summary),
                    title=f"[bold magenta]{title}[/bold magenta]",
                    border_style="magenta",
                )
            )
        else:
            print(f"\n=== {title} ===")
            print(report.final_summary)
            print("=" * 40)

    def show_health(self, checks: Iterable[AdapterHealth]) -> None:
        items = list(checks)
        if self._rich and self._console:
            table = Table(title="AgentDuet CLI Health")
            table.add_column("Agent", style="bold")
            table.add_column("Command")
            table.add_column("Status")
            table.add_column("Resolved Path / Note")
            for item in items:
                status = "[green]READY[/green]" if item.available else "[red]MISSING[/red]"
                table.add_row(
                    item.agent,
                    item.command,
                    status,
                    item.resolved_path or item.note,
                )
            self._console.print(table)
        else:
            for item in items:
                status = "READY" if item.available else "MISSING"
                print(
                    f"- {item.agent:10s} cmd={item.command:10s} [{status}] {item.resolved_path or item.note}"
                )

    def show_sessions(self, sessions: list[SessionRecord], *, active_id: str | None = None) -> None:
        if not sessions:
            self.info("No saved sessions yet.")
            return
        if self._rich and self._console:
            table = Table(title="Saved Sessions")
            table.add_column("Session ID", style="cyan")
            table.add_column("Turns", justify="right")
            table.add_column("Updated")
            table.add_column("Title")
            for rec in sessions:
                marker = " *" if rec.session_id == active_id else ""
                turns = str(len(rec.context.get("turns", [])))
                table.add_row(
                    rec.session_id + marker,
                    turns,
                    rec.updated_at[:19].replace("T", " "),
                    rec.title,
                )
            self._console.print(table)
        else:
            for rec in sessions:
                marker = "*" if rec.session_id == active_id else " "
                turns = len(rec.context.get("turns", []))
                print(f"{marker} {rec.session_id}  turns={turns:3d}  {rec.updated_at[:19]}  {rec.title}")

    def show_history(self, turns: list[ConversationTurn]) -> None:
        if not turns:
            self.info("No messages in this session yet.")
            return
        for t in turns:
            snippet = t.content if len(t.content) <= 240 else t.content[:237] + "..."
            color = _AGENT_COLORS.get(t.speaker.lower(), "white")
            if self._rich and self._console:
                self._console.print(
                    f"[bold {color}]#{t.turn_id} {t.speaker.upper()}[/bold {color}]: {snippet}"
                )
            else:
                print(f"#{t.turn_id} {t.speaker.upper()}: {snippet}")

    def show_help(self) -> None:
        help_text = (
            "Addressing Agents:\n"
            "  gemini, <msg>             Send to Gemini (Antigravity CLI) with shared context\n"
            "  codex, <msg>              Send to Codex (Codex CLI) with shared context\n"
            "  both, <msg>               Send to BOTH concurrently\n"
            "  @gemini / @codex / @both  Alternate mention syntax (also supports Chinese '，' / '：')\n\n"
            "Commands:\n"
            "  /auto [-i|-u] [N] <goal>  Autonomous ping-pong dialogue until converged\n"
            "                            (-u unattended [default], -i interactive ask-user)\n"
            "  /debate [rounds] <topic>  Run structured multi-round debate (default: 3 rounds)\n"
            "  /agents                   Check agent CLI health & native session IDs\n"
            "  /history                  Show shared conversation turns\n"
            "  /compact                  Compress older turns into a rolling summary\n"
            "  /sessions                 List persisted sessions\n"
            "  /resume <session_id>      Resume a previous session\n"
            "  /fork [title]             Branch current conversation into a new session\n"
            "  /export <file.md>         Export current transcript to Markdown\n"
            "  /clear                    Clear current session context & native bindings\n"
            "  /default <agent|both>     Switch default target (gemini | codex | both)\n"
            "  /help                     Show this help\n"
            "  /quit                     Save and exit"
        )
        if self._rich and self._console:
            self._console.print(Panel(help_text, title="[bold]AgentDuet Help[/bold]"))
        else:
            print(help_text)
