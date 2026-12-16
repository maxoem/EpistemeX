# [ISSUE-121] Monorepo CI/CD Hardening, Leaf-Package Isolation & Suite 12 Plugin Blueprint

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-121` |
| **Domain / Category** | `14-Monorepo CI/CD & Governance` (GitHub Actions, Build Isolation, Supply-Chain Hardening) |
| **Target Package(s)** | `.github/workflows/`, `Dockerfile`, `zensical.toml`, `pyproject.toml`, `packages/episteme-contracts/`, `packages/epistemetrics/` |
| **Priority** | **High** |
| **Status** | `Implemented` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | `ISSUE-119` (`Implemented`) |
| **Governing ADR** | [ADR-0026](../../docs/adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md) |

---

## 1. Architectural Problem Statement

Episteme now consists of five workspace packages (`episteme-contracts`, `episteme-pipeline`, `epistemetrics`, `episteme-eval`, `episteme-studio`) with two opt-in plugin packages (`episteme-formal`, `episteme-worldmodel`) planned in Suite 12. Inspection of [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`.github/workflows/zensical-docs.yml`](../../.github/workflows/zensical-docs.yml), [`.github/workflows/docker.yml`](../../.github/workflows/docker.yml), and [`Dockerfile`](../../Dockerfile) identified five CI/CD gaps:

1. **Shared Workspace `.venv` Masks Leaf Packaging Bugs:** `ci.yml` ran a single `uv sync --frozen` across all workspace members. While AST boundary tests (`tests/architecture/test_package_boundaries.py`) guard against forbidden imports, they did not verify that building and installing `episteme-contracts` or `epistemetrics` wheels into an isolated virtualenv (with zero workspace siblings and no root `pythonpath`) succeeds cleanly.
2. **Push-Only Documentation Validation:** `zensical-docs.yml` executed `uv run zensical build --clean` only on `push` to `master`, never on `pull_request`, and omitted `--strict` (while `zensical.toml` had `strict = false`).
3. **Push-Only Docker Validation & Suboptimal Layer Caching:** `docker.yml` ran only on `push` to `master` / releases, and `Dockerfile` copied full `packages/*` directories before `uv sync`, invalidating third-party dependency layers on every `.py` edit.
4. **Supply-Chain & Branch-Protection Gaps:** Workflows used unpinned mutable action tags (`@v3`/`@v4`/`@v5`/`@v7`), `Dockerfile` pulled `ghcr.io/astral-sh/uv:latest`, fork PRs could fail on `action-junit-report` permissions, and path-filtered jobs lacked a single `ci-gate` aggregator for GitHub Required Status Checks.
5. **Upcoming Heterogeneous Suite 12 Toolchains:** Future `episteme-formal` (Lean 4 / `elan` / `lake` / Z3) and `episteme-worldmodel` (`worldmodel[train]` PyTorch / PyG) must remain isolated from the unified 5-package core `test` job once introduced.

---

## 2. Implemented CI/CD Architecture & Deliverables

### 2.1 Unified Core Workspace Tests + Wheel-Isolated Leaf Jobs
- Kept the unified `test` job in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) for all five core packages + `tests/architecture/`.
- Added standalone wheel-isolation jobs building with `uv build --wheel` and installing into `/tmp/iso-*` venvs with `-o pythonpath=` and explicit sibling-absence assertions:
  - **`contracts-isolation`:** Builds and tests `episteme-contracts` standalone.
  - **`epistemetrics-isolation`:** Builds and tests `epistemetrics` standalone (guarded the optional `episteme_contracts` bridge test in `packages/epistemetrics/tests/test_similarity_and_grounding.py` with `pytest.importorskip`).

### 2.2 PR-Time Strict Docs & Fast `amd64` Docker Build Gates
- **PR Docs Gate (`docs-strict`):** Runs `uv sync --frozen --only-group dev` + `uv run --no-sync zensical build --clean --strict` on `pull_request` for docs/src changes (excluding `frontend/**` and `**/tests/**`). Upgraded [`.github/workflows/zensical-docs.yml`](../../.github/workflows/zensical-docs.yml) and [`zensical.toml`](../../zensical.toml) to `strict = true` / `--strict`.
- **PR Docker Build Check (`docker-check`):** Runs `docker/build-push-action` (`push: false`, `platforms: linux/amd64`, read-only `cache-from` without `cache-to`) on `pull_request` for `studio-lite` (and `studio` when `Dockerfile`/`.dockerignore`/`pyproject.toml`/`uv.lock` changes).
- **Dockerfile Layer Optimization:** Refactored [`Dockerfile`](../../Dockerfile) to pin `ghcr.io/astral-sh/uv:0.9.30` and run `uv sync --no-install-workspace` (plus CPU `sentence-transformers` in `python-builder-full`) before copying package source trees, installing workspace packages non-editably in a fast final step (`--inexact` for `python-builder-full`).

### 2.3 PEP 561 `py.typed` & Static Type Checking (`basedpyright`)
- Added `py.typed` and `[tool.setuptools.package-data]` to `packages/epistemetrics/` (`episteme-contracts` and `episteme-eval` already included `py.typed`).
- Configured `[tool.basedpyright]` (`standard` mode, Python 3.13) in root `pyproject.toml` and added a parallel `typecheck` job (`uvx basedpyright==1.40.2`) covering `packages/episteme-contracts/src` (0 errors, 0 warnings).

### 2.4 Supply-Chain Hardening & Required-Check Aggregator
- Pinned every third-party GitHub Action across `ci.yml`, `zensical-docs.yml`, and `docker.yml` to immutable 40-character commit SHAs.
- Guarded `mikepenz/action-junit-report` on fork PRs where write permissions are unavailable.
- Added a final `ci-gate` aggregator job (`if: always()`) so GitHub branch protection can require a single stable check alongside path-filtered jobs.

### 2.5 Suite 12 Plugin CI Pattern (Deferred Until Packages Exist)
- Dormant Suite 12 YAML jobs are intentionally not committed ahead of time. When `packages/episteme-formal/` and `packages/episteme-worldmodel/` land, add path-filtered jobs (`formal-plugin` on `packages/episteme-formal/**` + `packages/episteme-contracts/**` with `elan`/`.olean` cache; `worldmodel-plugin` on `packages/episteme-worldmodel/**` + `packages/episteme-contracts/**` for fast CPU tests) and wire them into `ci-gate.needs` without modifying the unified core `test` job.

---

## 3. Acceptance Criteria

- [x] Add `contracts-isolation` and `epistemetrics-isolation` wheel/venv isolation jobs in `.github/workflows/ci.yml` and fix unguarded sibling import in `epistemetrics` tests.
- [x] Enforce `zensical build --strict` on pull requests (`docs-strict`), upgrade `.github/workflows/zensical-docs.yml` to `--strict`, and set `strict = true` in `zensical.toml`.
- [x] Add a fast, cache-safe `pull_request` Docker build-only validation job (`docker-check`, `linux/amd64`, `push: false`, read-only cache) and optimize `Dockerfile` layer caching.
- [x] Ensure PEP 561 `py.typed` markers on `episteme-contracts` and `epistemetrics`, configure `[tool.basedpyright]`, and add a CI `typecheck` gate covering `episteme-contracts`.
- [x] Pin GitHub Actions to commit SHAs, pin `uv` in `Dockerfile`, guard fork PR JUnit publishing, add `ci-gate` aggregator, and document the Suite 12 plugin CI pattern without committing dormant jobs.
