# Example: Basic Multi-Agent Chat

```bash
agentduet
```

```text
you> gemini, Propose a caching strategy for streaming TTS audio chunks.
# Gemini responds with a ring-buffer design.

you> codex, Review Gemini's ring-buffer proposal for race conditions.
# Codex automatically sees Gemini's answer in shared context and flags lock contention.

you> gemini, Respond to Codex's concern and revise the interface.
# Gemini sees only Codex's new critique (no duplicated history) and updates the design.

you> /export ./tts_cache_discussion.md
you> /quit
```
