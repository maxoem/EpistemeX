# syntax=docker/dockerfile:1

# ─────────────────────────────────────────────────────────────────────────────
# Stage 1: Build Episteme Studio Frontend (Vite / React / TypeScript)
# ─────────────────────────────────────────────────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /app/packages/episteme-studio/frontend

# Install package dependencies first for layer caching
COPY packages/episteme-studio/frontend/package*.json ./
RUN npm ci

# Copy full frontend sources and compile static bundle into static/
COPY packages/episteme-studio/frontend ./
RUN npm run build

# ─────────────────────────────────────────────────────────────────────────────
# Stage 2: Python Builder Base (build toolchain + uv + workspace sources)
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.13-slim AS python-builder-base

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install uv from official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# Copy workspace manifests and package sources
COPY pyproject.toml uv.lock README.md ./
COPY packages/episteme-contracts packages/episteme-contracts
COPY packages/epistemetrics packages/epistemetrics
COPY packages/episteme-pipeline packages/episteme-pipeline
COPY packages/episteme-eval packages/episteme-eval
COPY packages/episteme-studio packages/episteme-studio

# Copy pre-compiled frontend assets from Stage 1 into studio static dir
COPY --from=frontend-builder \
    /app/packages/episteme-studio/src/episteme_studio/static \
    /app/packages/episteme-studio/src/episteme_studio/static

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

# ─────────────────────────────────────────────────────────────────────────────
# Stage 2a: Lite Builder (Studio read-plane + Neo4j only)
# ─────────────────────────────────────────────────────────────────────────────
FROM python-builder-base AS python-builder-lite

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package episteme-studio --extra neo4j

# ─────────────────────────────────────────────────────────────────────────────
# Stage 2b: Full Builder (Studio + Pipeline + Eval + Neo4j + Langfuse + CPU torch)
# ─────────────────────────────────────────────────────────────────────────────
FROM python-builder-base AS python-builder-full

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package episteme-studio --extra worker && \
    uv pip install --python /app/.venv/bin/python --torch-backend=cpu "sentence-transformers==6.0.1"

# ─────────────────────────────────────────────────────────────────────────────
# Stage 3: Shared Clean Runtime Base (no build tools, no uv, no cache)
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime-base

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create unprivileged user and persistent data directories before copying .venv
# so OverlayFS never triggers a copy-up on the virtual environment
RUN groupadd -g 10001 episteme && \
    useradd -u 10001 -g episteme -m -s /bin/bash episteme && \
    mkdir -p /app/.pipeline_runs /app/.pipeline_artifacts /app/evaluation/reports /app/data/uploads && \
    chown -R episteme:episteme /app

ENV PATH="/app/.venv/bin:$PATH"
ENV HOST=0.0.0.0
ENV PORT=8000
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

ENTRYPOINT ["/app/.venv/bin/episteme-studio"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000", "--demo"]

# ─────────────────────────────────────────────────────────────────────────────
# Target 1: studio-lite (Read-plane UI + Neo4j)
# ─────────────────────────────────────────────────────────────────────────────
FROM runtime-base AS studio-lite

COPY --from=python-builder-lite --chown=episteme:episteme /app/.venv /app/.venv
USER episteme

# ─────────────────────────────────────────────────────────────────────────────
# Target 2 (Default): studio (Studio + Pipeline + Eval + Neo4j + Langfuse + CPU reranker)
# ─────────────────────────────────────────────────────────────────────────────
FROM runtime-base AS studio

COPY --from=python-builder-full --chown=episteme:episteme /app/.venv /app/.venv
USER episteme
