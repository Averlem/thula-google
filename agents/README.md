# thula_agents: the ADK agents (project doc §5.3)

There are 11 agents: an `orchestrator` that routes by role, plus 10 specialists. Each specialist's tools are exactly its §5.3 allowlist (see `tools.SPEC_ALLOWLIST`). Every tool is a thin HTTP client to the Thula API (docs/api.md).

## Local use

Set `THULA_MODE=local`. The tools then send the headers `X-Demo-Role`, `X-Demo-Teacher` and `X-Demo-School`, and `thula_agents.local.chat()` runs `InMemoryRunner`.

The API serves the assistants at `POST /assistant/{agent}/query`.

Tests: `.venv/bin/pytest -q agents/tests`. They make no network or LLM calls.

## Routing

`root_agent` is an `EntryRouter` over the LLM orchestrator. The API opens each session with the assistant the page
asked for (`entry_agent` in session state, next to the verified `user:role` / `user:teacher_id` / `user:school_id`).
The router runs that specialist directly: no model call is spent on routing and the model cannot switch assistant
(specialists cannot transfer to peers or back to the orchestrator). Only `entry_agent = "orchestrator"` (open chat)
is routed by the LLM. The router, every agent's role guard and the API all check the role (defence in depth). The
same graph runs in-process (`local.py`, local development) and on Agent Engine.

## Agent Engine (Terraform `google_vertex_ai_reasoning_engine`, `infra/agent_engine.tf`)

- **Image:** `spec.source_code_spec.inline_source` is a tar.gz of this folder, built by Agent Engine from
  `Dockerfile` (`image_spec {}`). `entrypoint.sh` runs `adk api_server` (google-adk 2.16) with:
  - `--gemini_enterprise_app_name=thula_agents`, which registers `/api/reasoning_engine` (`:query`) and
    `/api/stream_reasoning_engine` (`:streamQuery`). Without it both return 404.
  - Sessions and Memory Bank in this engine: `agentengine://projects/<p>/locations/<l>/reasoningEngines/<id>`,
    from the injected `GOOGLE_CLOUD_AGENT_ENGINE_ID`. The container refuses to start without it.
- **Class methods:** `class_methods.json`, generated from ADK's own deploy list (`adk deploy agent_engine`); a test
  checks it still matches the installed ADK. Regenerate it when upgrading google-adk.
- **Model location:** agents call Gemini on `THULA_GEMINI_LOCATION` (global). `GOOGLE_CLOUD_LOCATION` is the
  engine's region (asia-south1), where the latest Gemini models are not served.
- **Service account** `thula-agents`: `roles/aiplatform.user` (Gemini), `roles/aiplatform.sessionUser` and
  `roles/aiplatform.memoryUser` (since 7 Dec 2026 not part of aiplatform.user), `roles/modelarmor.user`, and
  `roles/run.invoker` on the API.
- **Environment:** `THULA_MODE`, `THULA_API_URL` (the API's deterministic URL), `THULA_MODEL_FLASH`,
  `THULA_GEMINI_LOCATION`, `THULA_PROJECT`, `THULA_AGENT_LOCATION`, Model Armor template and location.
  `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION` are reserved: Agent Engine sets them.
- **The API** (`api/thula/api/routes_ask.py`) gets the engine's id in `THULA_AGENT_ENGINE`. It creates a session
  with `:query` (`async_create_session`, state = identity + `entry_agent`) and runs a turn with
  `:streamQuery?alt=sse` (`async_stream_query`). It records who opened each session for which assistant, and only
  that caller can continue it. `api/tests/test_agent_engine_contract.py` runs this client against ADK's real server
  with the container's options, offline.
- **Cost:** `min_instances = 0` by default (scale to zero; a cold start of several seconds on the first turn).

## Safety

- **Role guard:** a `before_agent_callback` on every agent. A role reaches only its own assistants.
- **Model Armor:** when `THULA_MODEL_ARMOR_TEMPLATE` is set, prompts and responses are screened through `sanitizeUserPrompt` and `sanitizeModelResponse`. Screening fails closed.
- **Memory Bank:** gets only the allowlisted case facts (`guards.CASE_FACT_KEYS`). Reasons, documents and free text are never stored, and any line matching NIC, phone or health patterns is dropped.
