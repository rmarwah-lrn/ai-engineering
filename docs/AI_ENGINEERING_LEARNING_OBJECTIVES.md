# AI Engineering Learning Objectives

This roadmap expands the course labs into a practical AI engineering capability: building agents, integrating them safely, grounding them in enterprise knowledge, measuring their quality, and operating them responsibly.

## Learning areas

| Area | What to know | Tools and frameworks to try |
|---|---|---|
| **Coding agents and AI in the SDLC** | How agents write, review, and test code; where they fail; and how to roll them out safely | Claude Code, OpenAI Codex, Cursor, and AI code review in pull requests |
| **Agent tooling and integration** | How to connect agents to internal systems with explicit permissions and safe interfaces | MCP servers and clients, Claude Agent SDK or OpenAI Agents SDK, LangGraph |
| **Knowledge and retrieval (RAG)** | How to ground agents in company documents, source code, and tickets | Embeddings, pgvector, reranking, LlamaIndex, and graph basics with Neo4j |
| **Evaluation** | How to measure quality before and after prompts, models, tools, or workflow changes | promptfoo, DeepEval or Ragas, LLM-as-judge, and regression sets in CI |
| **Observability and cost** | How to trace requests, measure usage, attribute spend to teams, and connect cost to outcomes | Langfuse or Arize Phoenix; an LLM gateway such as LiteLLM for routing, budgets, and rate limits |
| **Guardrails and security** | How to handle prompt injection, data leakage, agent permissions, and untrusted execution | OWASP Top 10 for LLM applications, NeMo Guardrails or Guardrails AI, E2B, gVisor, and Firecracker |
| **Governance** | How to define acceptable use, protect sensitive data, create audit trails, and apply risk frameworks | NIST AI Risk Management Framework, ISO 42001 overview, and a HIPAA-aware healthcare data policy |
| **Productivity measurement** | How to show that AI improved engineering or business outcomes rather than merely increasing activity | DORA metrics, the SPACE framework, and before/after studies |

## Evidence to build through the labs

For each area, the goal is to produce a small working artifact, a measurement, and a short explanation of the tradeoffs. The final portfolio should demonstrate both implementation skill and platform judgment:

- a working agent or coding-agent workflow;
- a secured integration through tools or MCP;
- a grounded retrieval workflow with an evaluation set;
- traces, cost attribution, and operational dashboards;
- guardrail and failure-mode tests;
- a governance decision record; and
- a before/after productivity or quality report.

