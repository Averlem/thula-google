#!/bin/sh
# Start Ollama (model weights are baked into the image), wait until it answers, then the API.
set -e
ollama serve >/tmp/ollama.log 2>&1 &
for i in $(seq 1 60); do
  if curl -sf http://127.0.0.1:11434/api/tags >/dev/null; then break; fi
  sleep 1
done
exec uvicorn app:app --host 0.0.0.0 --port "${PORT:-8080}"
