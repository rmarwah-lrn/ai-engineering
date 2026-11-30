# Tech stack

- `backend/`: FastAPI and SQLite. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the amount.
- `agent/`: LangChain's `create_agent` on OpenRouter, with a harness of our own in plain Python (`agent/harness.py`) and no other agent framework. A queue agent runs the queue: it lists the waiting claims, keeps a to-do list and hands each claim to a fresh claim agent, whose entry point takes a claim id and a thread id. Our code enforces the run's cap, counts failed attempts and checks for missed claims. The agents reach claims, documents and their instructions only through the backend's API, and the claim agent looks up sections of the policy wording and the claims manual instead of reading whole documents. They use `deepseek/deepseek-v4.1-flash` with low reasoning effort by default, or the model in the environment variable `MODEL_NAME` if set, such as `openrouter/free`. A second implementation on the OpenAI Agents SDK, also on OpenRouter, runs both agents with the same tools for comparison; `AGENT_IMPL=openai` selects it, and `create_agent` stays the default.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. The agent never sees `data/evals/`, which holds the answer key.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. The OpenRouter key is `OPENROUTER_API_KEY` in `.env`.
