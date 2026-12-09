# thula-guard: Ollama + Gemma (CPU) + FastAPI in one container.
# Build from the repo root:  docker build -f guard/Dockerfile --build-arg GUARD_MODEL=gemma4:e4b -t thula-guard .
# Cloud Run: 4 vCPU, 16 GiB, concurrency 1-2, min instances 0, startup probe on /healthz.
# Pinned (version and digest) so a rebuild by anyone gets the same runtime; bump deliberately.
FROM ollama/ollama:0.40.21@sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd
ARG GUARD_MODEL=gemma4:e4b
ENV GUARD_MODEL=${GUARD_MODEL} OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS=/models OLLAMA_KEEP_ALIVE=-1 \
    PYTHONUNBUFFERED=1 PORT=8080
# Retries ride out Ubuntu mirror syncs ("File has unexpected size"), which failed a build on 9 Dec 2026.
RUN apt-get -o Acquire::Retries=5 update && apt-get -o Acquire::Retries=5 install -y --no-install-recommends python3 python3-pip curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY guard/requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt
# Bake the weights into the image so cold starts do not download them.
# A failed pull must fail the build (otherwise the image silently ships without a model).
RUN (ollama serve >/tmp/ollama.log 2>&1 &) && sleep 5 \
    && ollama pull "${GUARD_MODEL}" \
    && ollama list | grep -q "${GUARD_MODEL%%:*}" \
    && (pkill ollama || true)
COPY api/thula/__init__.py api/thula/config.py /app/thula/
COPY api/thula/intake/__init__.py api/thula/intake/redact.py /app/thula/intake/
COPY guard/app.py guard/entrypoint.sh /app/
ENTRYPOINT ["/app/entrypoint.sh"]
