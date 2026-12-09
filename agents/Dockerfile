# Agent Engine image (Terraform: google_vertex_ai_reasoning_engine.spec.source_code_spec.image_spec).
# Mirrors the Dockerfile that `adk deploy agent_engine` (google-adk 2.16) renders: the container runs
# `adk api_server` with Agent Engine Sessions and Memory Bank and the Agent Engine routes (see entrypoint.sh).
# The class methods it serves are declared in class_methods.json (Terraform spec.class_methods).
FROM python:3.12-slim
WORKDIR /app
RUN adduser --disabled-password --gecos "" myuser
USER myuser
ENV PATH="/home/myuser/.local/bin:$PATH" \
    GOOGLE_GENAI_USE_ENTERPRISE=1 \
    PYTHONUNBUFFERED=1
COPY --chown=myuser:myuser requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY --chown=myuser:myuser thula_agents/ /app/agents/thula_agents/
COPY --chown=myuser:myuser entrypoint.sh /app/entrypoint.sh
# Production-safe: drop the dev server like the ADK template does.
RUN python -c "import os, glob, google.adk.cli as cli; d = os.path.dirname(cli.__file__); [os.remove(f) for f in glob.glob(os.path.join(d, 'dev_server*'))]" || true
EXPOSE 8080
CMD ["/app/entrypoint.sh"]
