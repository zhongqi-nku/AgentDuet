# Example: Structured Multi-Agent Debate

```bash
agentduet debate --rounds 3 "How to stabilize autoregressive video generation?"
```

Or inside an interactive session:

```text
you> /debate 3 How to stabilize autoregressive video generation?
```

Workflow executed automatically:
1. **Round 1 (Proposal)**: Gemini and Codex independently propose solutions in parallel.
2. **Round 2 (Critique)**: Gemini receives Codex's proposal and critiques it; Codex receives Gemini's proposal and critiques it (in parallel).
3. **Round 3 (Rebuttal)**: Both respond to peer critiques, refine their plans, and highlight remaining disagreements.
4. **Synthesis**: The coordinator emits a structured summary and saves the full transcript to the session store.
