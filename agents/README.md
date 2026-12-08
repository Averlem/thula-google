# thula_agents: the ADK agents (project doc §5.3)

There are 11 agents: an `orchestrator` that routes by role, plus 10 specialists. Each specialist's tools are exactly its §5.3 allowlist (see `tools.SPEC_ALLOWLIST`). Every tool is a thin HTTP client to the Thula API (docs/api.md).

## Local use

Set `THULA_MODE=local`. The tools then send the headers `X-Demo-Role`, `X-Demo-Teacher` and `X-Demo-School`, and `thula_agents.local.chat()` runs `InMemoryRunner`.

The API serves the assistants at `POST /assistant/{agent}/query`.

Tests: `.venv/bin/pytest -q agents/tests`. They make no network or LLM calls.

## Agent Engine (Terraform `google_vertex_ai_reasoning_engine`)

ADK 2.16 deploys an image that runs `adk api_server`. See `agents/Dockerfile`, which mirrors ADK's own template. Configure the resource as follows:

- `spec.source_code_spec.inline_source.source_archive`: base64 of a tar.gz of this `agents/` folder.
- `spec.source_code_spec.image_spec {}`: the Dockerfile at the archive root.
- `spec.agent_framework = "google-adk"`.
- `spec.class_methods`: ADK's `_AGENT_ENGINE_CLASS_METHODS`. The ones this demo uses are `async_create_session` and `async_stream_query`.
- `spec.service_account`: the thula-agents SA. It needs `roles/aiplatform.user`, `roles/modelarmor.user`, and `roles/run.invoker` on the API.
- `deployment_spec.env`:
  - `GOOGLE_CLOUD_PROJECT`
  - `GOOGLE_CLOUD_LOCATION`
  - `THULA_MODE=cloud`
  - `THULA_API_URL`
  - `THULA_MODEL_FLASH`
  - `THULA_MODEL_ARMOR_TEMPLATE`
  - `THULA_MODEL_ARMOR_LOCATION`

Session and Memory Bank storage comes from `agentengine://$GOOGLE_CLOUD_AGENT_ENGINE_ID`, which the runtime injects.

A `python_spec` alternative is unverified with ADK 2.16. It would use `entrypoint_module = "thula_agents.agent"`, `entrypoint_object = "root_agent"` and `requirements_file = "requirements.txt"`, and would need an `AdkApp` wrapper from `google-cloud-aiplatform[adk,agent_engines]`, which is not installed here.

The API calls the engine over REST:

- `:query` with `class_method` set to `async_create_session`, which creates a session whose state carries the role.
- `:streamQuery?alt=sse` with `class_method` set to `async_stream_query`, which runs a turn.

## Safety

- **Role guard:** a `before_agent_callback` on every agent. A role reaches only its own assistants.
- **Model Armor:** when `THULA_MODEL_ARMOR_TEMPLATE` is set, prompts and responses are screened through `sanitizeUserPrompt` and `sanitizeModelResponse`. Screening fails closed.
- **Memory Bank:** gets only the allowlisted case facts (`guards.CASE_FACT_KEYS`). Reasons, documents and free text are never stored, and any line matching NIC, phone or health patterns is dropped.
