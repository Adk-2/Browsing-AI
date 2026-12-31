# syntax=docker/dockerfile:1
FROM node:22.18.0-bookworm-slim@sha256:752ea8a2f758c34002a0461bd9f1cee4f9a3c36d48494586f60ffce1fc708e0e AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=secret,id=trusted_ca \
    if [ -f /run/secrets/trusted_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/trusted_ca; fi; \
    npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

FROM mcr.microsoft.com/playwright/python:v1.65.3-noble@sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6 AS wheels
COPY deployment/requirements.lock /requirements.lock
RUN --mount=type=secret,id=trusted_ca \
    if [ -f /run/secrets/trusted_ca ]; then export PIP_CERT=/run/secrets/trusted_ca; fi; \
    python -m pip download --disable-pip-version-check --require-hashes --only-binary=:all: \
      --dest /wheels -r /requirements.lock

FROM mcr.microsoft.com/playwright/python:v1.65.3-noble@sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6 AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright WEBWEAVER_BROWSER=chromium \
    AGENT_DB_PATH=/data/history.sqlite3 BROWSING_AI_MODEL_MODE=offline WEBWEAVER_LOGS=1 \
    XDG_CACHE_HOME=/tmp/webweaver-cache
WORKDIR /app
COPY deployment/requirements.lock /app/deployment/requirements.lock
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels \
    python -m pip install --disable-pip-version-check --no-cache-dir --no-index \
      --find-links=/wheels --require-hashes -r /app/deployment/requirements.lock \
    && python -m pip check \
    && groupadd --gid 10001 webweaver \
    && useradd --uid 10001 --gid 10001 --create-home webweaver \
    && mkdir /data && chown 10001:10001 /data
COPY api/ /app/api/
COPY agent/ /app/agent/
COPY browser/ /app/browser/
COPY llm/ /app/llm/
COPY memory/ /app/memory/
COPY tools/ /app/tools/
COPY knowledge/ /app/knowledge/
COPY public_research/ /app/public_research/
COPY research/ /app/research/
COPY research_workflow/ /app/research_workflow/
COPY deployment/__init__.py deployment/healthcheck.py deployment/smoke.py /app/deployment/
COPY tests/fixtures/interaction_demo.html /app/tests/fixtures/interaction_demo.html
COPY tests/fixtures/knowledge/corpus.json /app/tests/fixtures/knowledge/corpus.json
COPY --from=frontend /frontend/dist/ /app/frontend/dist/
USER 10001:10001
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=5s --timeout=3s --start-period=15s --retries=3 CMD ["python", "-m", "deployment.healthcheck"]
CMD ["python", "-m", "api.web"]

FROM runtime AS tests
COPY tests/ /app/tests/
COPY answer_quality/ /app/answer_quality/
COPY security_evaluation/ /app/security_evaluation/
COPY database_learning/ /app/database_learning/
COPY deployment/ /app/deployment/
COPY requirements.txt requirements-research.txt requirements-databases.txt /app/
COPY live_llm_demo.py /app/live_llm_demo.py
COPY memory_demo.py /app/memory_demo.py
ENV AGENT_DB_PATH=/tmp/webweaver-test-history.sqlite3 WEBWEAVER_LOGS=0 WEBWEAVER_SCREENSHOT_DIR=/tmp/screenshots
CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]
