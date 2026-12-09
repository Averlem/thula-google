#!/bin/sh
# Start Ollama (model weights are baked into the image), load the model, then the API.
set -e
ollama serve >/tmp/ollama.log 2>&1 &
for i in $(seq 1 60); do
  if curl -sf http://127.0.0.1:11434/api/tags >/dev/null; then break; fi
  sleep 1
done
# Load the weights into memory now, so the startup probe (and not the first request) waits for them.
curl -sf http://127.0.0.1:11434/api/generate -d "{\"model\": \"${GUARD_MODEL}\", \"prompt\": \"\", \"keep_alive\": -1}" >/dev/null \
  || echo "warm-up failed; the first request will load the model" >&2
exec uvicorn app:app --host 0.0.0.0 --port "${PORT:-8080}"
