"""Three-layer ContextManager tests: shared context, independent memory, no duplication."""

from agentduet.core.context import ContextManager


def test_shared_context_with_independent_native_memory_avoids_duplication():
    ctx = ContextManager(
        agent_roles={"gemini": "Gemini role", "codex": "Codex role"},
        max_shared_turns=10,
    )

    # Turn 1: User asks Gemini.
    t1 = ctx.add_turn("user", "Propose a stabilization method.", targets=["gemini"])
    p_gem_1 = ctx.build_prompt("gemini", "Propose a stabilization method.", exclude_turn_ids={t1.turn_id})
    assert "[Role]" in p_gem_1
    assert "Propose a stabilization method." in p_gem_1

    t2 = ctx.add_turn("gemini", "Use finite-time gain analysis.")
    ctx.mark_agent_synced("gemini", up_to_turn_id=t2.turn_id, native_session_id="agy-1")

    # Turn 2: User asks Codex (fresh native session) -> Codex sees Gemini's answer.
    t3 = ctx.add_turn("user", "Critique Gemini's idea.", targets=["codex"])
    p_cdx_1 = ctx.build_prompt("codex", "Critique Gemini's idea.", exclude_turn_ids={t3.turn_id})
    assert "Use finite-time gain analysis." in p_cdx_1

    t4 = ctx.add_turn("codex", "Linear gain misses nonlinear drift.")
    ctx.mark_agent_synced("codex", up_to_turn_id=t4.turn_id, native_session_id="cdx-1")

    # Turn 3: User asks Gemini to respond to Codex.
    # Gemini already has a native session synced up to t2, so it must ONLY get
    # the new delta (t3, t4) and MUST NOT repeat its own earlier turn t2 or role!
    t5 = ctx.add_turn("user", "Respond to Codex.", targets=["gemini"])
    p_gem_2 = ctx.build_prompt("gemini", "Respond to Codex.", exclude_turn_ids={t5.turn_id})
    assert "[Role]" not in p_gem_2
    assert "Use finite-time gain analysis." not in p_gem_2
    assert "Linear gain misses nonlinear drift." in p_gem_2
    assert "[New Shared Context Since Your Last Turn]" in p_gem_2


def test_context_compaction():
    ctx = ContextManager(max_shared_turns=6)
    for i in range(12):
        ctx.add_turn("user" if i % 2 == 0 else "gemini", f"Message number {i}")

    folded = ctx.compact(keep_recent=4)
    assert folded > 0
    assert len(ctx.turns) == 4
    assert ctx.shared_summary != ""
