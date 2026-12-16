# Docker Deployment Guide

Episteme Studio is distributed as a multi-architecture container image via the **GitHub Container Registry (GHCR)**.

```text
ghcr.io/maxoem/episteme-studio:latest
```

Supported architectures: `linux/amd64`, `linux/arm64` (Apple Silicon, ARM servers).

### Image Build Targets

The `Dockerfile` defines two multi-stage targets:

| Target | Included Packages | Recommended Use |
| :--- | :--- | :--- |
| `studio-lite` | Studio read-plane UI/API, `episteme-contracts`, `epistemetrics` (`igraph`, `pyyaml`), Neo4j driver | **Public demos, test environments, and read-only artifact inspection** (smaller image, lower memory, no pipeline/LLM/PyTorch attack surface). |
| `studio` *(default)* | Everything in `studio-lite` plus `episteme-pipeline`, `episteme-eval`, Langfuse SDK, and CPU `sentence-transformers` | Local full-stack workbenches requiring pipeline execution or evaluation workers. |

To build `studio-lite` locally:

```bash
docker build --target studio-lite -t episteme-studio:lite .
```

---

## 1. Quick Start: Interactive Demo Mode

To explore Episteme Studio without installing Node, Python, or external databases, launch the container in `--demo` mode:

```bash
docker run -d --rm \
  --name episteme-studio \
  -p 8000:8000 \
  ghcr.io/maxoem/episteme-studio:latest
```

Open your browser at [http://localhost:8000](http://localhost:8000).

In `--demo` mode:
* Packaged demonstration datasets (*Festinger 1959*, *Physics*, *Psychology*) are automatically loaded into the workspace.
* Graph projection runs directly from canned artifact envelopes.
* All epistemic metrics (QBAF gradual semantics, PageRank, Leiden communities) run deterministically in-memory via `epistemetrics`.
* No Neo4j instance or LLM API keys are required.

---

## 2. Inspecting Your Own Pipeline Runs

If you have executed pipeline runs on your host machine, mount your local manifest and artifact directories into the container:

```bash
docker run -d --rm \
  --name episteme-studio \
  -p 8000:8000 \
  -v $(pwd)/.pipeline_runs:/app/.pipeline_runs \
  -v $(pwd)/.pipeline_artifacts:/app/.pipeline_artifacts \
  -v $(pwd)/evaluation/reports:/app/evaluation/reports \
  ghcr.io/maxoem/episteme-studio:latest \
  serve --host 0.0.0.0 --port 8000
```

---

## 3. Full Stack with Neo4j & Langfuse (`docker-compose`)

> [!WARNING]
> **Local development only.** The bundled `docker-compose.yml` publishes Neo4j (`7474`, `7687`) and Langfuse (`3000`) with hardcoded default credentials (`neo4j/episteme_password`, `admin@episteme.local/episteme_password`, static auth secrets) and enables `NEO4J_dbms_security_procedures_unrestricted=apoc.*`. **Do not expose this Compose stack directly to the public internet.** For public or shared test demos, use the standalone hardened `studio-lite` container below.

For users who want the complete local development and evaluation environment (Episteme Studio workbench, Neo4j graph database, and local Langfuse LLM observability with PostgreSQL), use the provided `docker-compose.yml`:

```bash
docker compose up -d
```

This launches the full integrated stack:
1. **Neo4j Community** on ports `7474` (browser) and `7687` (Bolt) with persistent volume `neo4j_data`.
2. **Langfuse Server (v2)** on port `3000` backed by **PostgreSQL 16** with persistent volume `langfuse_db_data`.
   - **Headless Auto-Provisioning**: Automatically bootstraps the organization (`Episteme`), project (`Episteme`), admin account, and API keys on first launch.
   - **Web UI**: Access at [http://localhost:3000](http://localhost:3000) using email `admin@episteme.local` and password `episteme_password`.
3. **Episteme Studio** on port `8000` connected to Neo4j via Bolt and pre-authenticated to Langfuse for immediate trace streaming.
   - **Workbench UI**: Access at [http://localhost:8000](http://localhost:8000).

To stop the services:
```bash
docker compose down
```

To wipe persistent database volumes when resetting:
```bash
docker compose down -v
```

---

## 4. Public Hosting, Test Environments & Hardened Sandbox Mode

When hosting Studio publicly or on a shared test server, build/pull the `studio-lite` target, enable `--read-only` mode, isolate egress on an `--internal` Docker network behind a TLS reverse proxy, and run the container with zero-trust flags:

```bash
# 1. Create an internal network with no outbound internet access
docker network create --internal demo-isolated

# 2. Launch the hardened studio-lite container (bind loopback or proxy-only)
docker run -d \
  --name episteme-studio-demo \
  --network demo-isolated \
  -p 127.0.0.1:8000:8000 \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --cap-drop=ALL \
  --security-opt=no-new-privileges \
  --pids-limit=128 \
  --memory=512m \
  --cpus=1.0 \
  -e EPISTEME_STUDIO_DEMO_MODE=true \
  -e EPISTEME_STUDIO_READ_ONLY=true \
  episteme-studio:lite \
  serve --host 0.0.0.0 --port 8000 --demo --read-only
```

> [!TIP]
> **Reverse proxy & private test environments:** Uvicorn serves plain HTTP. Always place a reverse proxy (Caddy, Nginx, or Traefik) in front of `127.0.0.1:8000` (or attached to `demo-isolated`) to handle TLS termination, request body size caps (e.g., `1m`), and per-IP rate limiting (especially on `POST /api/metric-executions`, `POST /api/overlays`, and `POST /api/engine/decision/test`).
> For a **private test environment**, either gate the proxy with HTTP Basic Auth / OAuth2 or set `-e EPISTEME_STUDIO_TOKEN=<strong-random-token>` so `/api/*` requests require `Authorization: Bearer <token>` (note that `/api/health` remains open for container health checks).

### Configuration Flags & Environment Variables

| Setting | CLI Flag | Environment Variable | Default | Purpose in Public Hosting |
| :--- | :--- | :--- | :--- | :--- |
| `demo_mode` | `--demo` | `EPISTEME_STUDIO_DEMO_MODE` | `false` | Binds canned demonstration runs, disables mandatory Neo4j connection. |
| `read_only` | `--read-only` | `EPISTEME_STUDIO_READ_ONLY` | `false` | Rejects all disk/database write mutations and external connection changes; forces offline sandbox execution. |
| `token` | `--token` | `EPISTEME_STUDIO_TOKEN` | `None` | Enforces `Authorization: Bearer <token>` on all `/api/*` endpoints (except `/api/health`). |

### Security & Sandboxing Guarantees

* **Endpoint Mutation & SSRF Blocking (`403 Forbidden`)**:
  - `POST /api/runs`: Run triggering is rejected with RFC 9457 problem type `read-only-mode`.
  - `POST /api/config/inputs/upload`: File uploading is forbidden (and capped at 10 MiB when writable).
  - `POST /api/config/prompts/resolve`: External (`langfuse`) and filesystem (`file`) prompt resolution is rejected.
  - `POST /api/config/langfuse/test`: Returns a disabled status without making outbound network requests.
  - `PUT /api/engine/settings`, `POST /api/engine/settings/reset`, `POST /api/engine/ontology/revisions/{id}/restore`: Modifying ontology schemas, aliases, and engine parameters is blocked.
  - `POST /api/engine/map-predicate`: Open-vocabulary predicate mapping is locked.
  - `POST /api/graph/connect`, `POST /api/graph/disconnect`: Dynamic Neo4j connection switching is blocked to prevent SSRF and shared state mutation.
  - `POST /api/evaluation/adjudications*`, `POST /api/evaluation/benchmarks`, `POST /api/evaluation/jobs*`, `POST /api/runs/{run_id}/decisions/{decision_id}/adjudicate`, `POST /api/runs/{run_id}/decisions/export-active-learning`, `POST /api/runs/{run_id}/review/stage`, `POST /api/runs/{run_id}/review/export-ledger`: Human adjudication, staging, evaluation job, and active-learning disk writes are rejected.
* **Bearer Token Authentication (`401 Unauthorized`)**:
  - When `EPISTEME_STUDIO_TOKEN` (or `--token`) is configured, every `/api/*` endpoint except `/api/health` enforces constant-time `Authorization: Bearer <token>` verification.
* **Decision Engine Sandboxing (`POST /api/engine/decision/test`)**:
  - On public demo or read-only instances, real model loading (`AutoDecisionEngine`, PyTorch, Transformers, Apple MLX) is **strictly bypassed**.
  - No Hugging Face Hub weight checkpoints are downloaded; no neural network models are loaded into RAM.
  - Playground requests are automatically routed to the in-memory, deterministic simulation stub (`is_mock = True`).
  - Inputs are bounded (`state[:10000]`, `question[:2000]`) to protect container memory.
  - Visitors can still interactively test premises, candidate labels, conformal prediction sets, and fast-exit routing in ~12ms with **zero tokens, zero network requests, and zero disk writes**.
* **Filesystem & Container Hardening**:
  - **`--read-only` Docker flag**: Mounts root container filesystem as read-only, with `--tmpfs /tmp:rw,noexec,nosuid,size=64m`.
  - **Dropped Capabilities & Process Limits**: `--cap-drop=ALL`, `--security-opt=no-new-privileges`, and `--pids-limit=128`.
  - **Non-Root Execution**: Runs as unprivileged user `episteme` (UID `10001`).
  - **Zero Egress Required**: Using `--network demo-isolated` (`--internal`) guarantees no outbound internet access, eliminating data exfiltration and SSRF risks at the network boundary.

