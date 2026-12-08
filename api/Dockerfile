# thula-api: FastAPI + OR-Tools CP-SAT. Build from the repo root:
#   docker build -f api/Dockerfile -t thula-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/api PORT=8080 THULA_MODE=cloud
WORKDIR /app

# poppler-utils: pdftoppm renders circular pages for the Gemini OCR path (compiler/ocr.py).
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
 && rm -rf /var/lib/apt/lists/*

# Dependencies first (cached layer), read from pyproject so there is a single dependency list.
COPY api/pyproject.toml /app/api/pyproject.toml
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('/app/api/pyproject.toml','rb'))['project']['dependencies']))" \
      > /app/requirements.txt \
 && pip install -r /app/requirements.txt

# Source and the public data it reads (thula.config.REPO resolves to /app).
COPY api/thula /app/api/thula
COPY data/rulebooks /app/data/rulebooks
COPY data/raw/moe2024 /app/data/raw/moe2024
COPY data/raw/circulars /app/data/raw/circulars
COPY data/circulars /app/data/circulars
COPY data/glossary /app/data/glossary
COPY data/derived /app/data/derived

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin thula \
 && mkdir -p /app/data/local && chown thula /app/data/local
USER 10001

EXPOSE 8080
# One worker: the solver is CPU-bound and uses its own threads; Cloud Run concurrency handles the rest.
CMD ["sh", "-c", "exec uvicorn thula.api.app:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
