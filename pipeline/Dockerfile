# Build from the repo root:  docker build -f pipeline/Dockerfile -t thula-pipeline .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 THULA_MODE=cloud
WORKDIR /app
COPY pipeline/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
# Only the pure-Python modules the pipeline needs (no OR-Tools in this image).
COPY api/thula/__init__.py api/thula/config.py api/thula/store.py api/thula/ai.py /app/thula/
COPY api/thula/intake /app/thula/intake
COPY pipeline/main.py /app/main.py
USER 65532
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
