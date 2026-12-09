#!/bin/sh
# Agent Engine container start (agents/Dockerfile). Serves the ADK app on :8080 with the routes Agent Engine calls.
#
# - --gemini_enterprise_app_name registers /api/reasoning_engine (:query) and /api/stream_reasoning_engine
#   (:streamQuery); without it both return 404 (google/adk/cli/fast_api.py, ADK 2.16).
# - Sessions and Memory Bank live in this engine. The full resource name is used because the short form
#   (agentengine://<id>) needs GOOGLE_CLOUD_PROJECT, a reserved name Terraform cannot set.
set -eu
id="${GOOGLE_CLOUD_AGENT_ENGINE_ID:-}"
if [ -z "$id" ]; then
  echo "FATAL: GOOGLE_CLOUD_AGENT_ENGINE_ID is not set (Agent Engine injects it); refusing to start without" \
       "persistent sessions and memory" >&2
  exit 1
fi
case "$id" in
  projects/*) engine="$id" ;;
  *) engine="projects/${THULA_PROJECT:?}/locations/${THULA_AGENT_LOCATION:-${GOOGLE_CLOUD_LOCATION:?}}/reasoningEngines/${id}" ;;
esac
echo "thula agents: sessions and memory in ${engine}" >&2
exec adk api_server --host=0.0.0.0 --port=8080 \
  --session_service_uri="agentengine://${engine}" \
  --memory_service_uri="agentengine://${engine}" \
  --gemini_enterprise_app_name=thula_agents \
  /app/agents
