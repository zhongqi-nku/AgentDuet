"""Router unit tests."""

from agentduet.core.router import ConversationRouter, RouteKind


def test_explicit_agent_routing():
    router = ConversationRouter(["gemini", "codex"], default_target="both")

    d1 = router.route("gemini, Explain finite-time gain.")
    assert d1.kind == RouteKind.AGENT
    assert d1.targets == ["gemini"]
    assert d1.message == "Explain finite-time gain."
    assert d1.explicit is True

    d2 = router.route("codex: Critique the assumption.")
    assert d2.targets == ["codex"]
    assert d2.message == "Critique the assumption."

    d3 = router.route("both, Compare your approaches.")
    assert d3.targets == ["gemini", "codex"]
    assert d3.message == "Compare your approaches."


def test_cjk_punctuation_and_at_mentions_and_aliases():
    router = ConversationRouter(["gemini", "codex"], default_target="both")

    d1 = router.route("gemini，你回应一下 Codex 的质疑。")
    assert d1.targets == ["gemini"]
    assert d1.message == "你回应一下 Codex 的质疑。"

    d2 = router.route("@codex check edge cases")
    assert d2.targets == ["codex"]
    assert d2.message == "check edge cases"

    d3 = router.route("agy, summarize the plan")
    assert d3.targets == ["gemini"]
    assert d3.message == "summarize the plan"


def test_default_target_and_commands():
    router = ConversationRouter(["gemini", "codex"], default_target="both")

    plain = router.route("What is the best architecture?")
    assert plain.kind == RouteKind.AGENT
    assert plain.targets == ["gemini", "codex"]
    assert plain.explicit is False

    cmd = router.route("/debate 3 How to stabilize autoregressive video generation?")
    assert cmd.kind == RouteKind.COMMAND
    assert cmd.command == "debate"
    assert cmd.args[0] == "3"
    assert "stabilize" in cmd.message

    empty = router.route("   ")
    assert empty.kind == RouteKind.EMPTY
