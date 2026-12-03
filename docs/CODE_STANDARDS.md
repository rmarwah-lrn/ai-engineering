# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.
7. The agent has five parts: the tools (`agent/api.py`), the claim graph (`agent/claim_graph.py`), the harness (`agent/harness.py`), the agent's service (`agent/service.py`) and the dispatcher (`agent/dispatcher.py`). The dispatcher reaches the claim agent only through `harness.work`, and choosing claims or running them is code, never a model.
8. Only the scoring of evaluations reads the answer key. No claim operation, tool or part of the agent may read it, and the dashboard reaches the agent's service only through the backend.
