# [ISSUE-121] Monorepo CI/CD Hardening, Leaf-Package Isolation & Suite 12 Plugin Jobs

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-121` |
| **Domain / Category** | `14-Monorepo CI/CD & Governance` (GitHub Actions, Build Isolation, Release Hygiene) |
| **Target Package(s)** | `.github/workflows/`, `packages/episteme-contracts/`, `packages/epistemetrics/`, `packages/episteme-formal/`, `packages/episteme-worldmodel/` |
| **Priority** | **High** |
| **Status** | `Open` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-119](../archived/13-core-architecture-and-docs-refactoring/ISSUE-119-monorepo-uv-packaging-hygiene-and-plugin-isolation.md) (`Implemented`) |
| **Governing ADR** | [ADR-0026](../../docs/adr/0026-contract-first-workspace-modular-runtime-and-systems-first-framing.md) |

---

## 1. Architectural Problem Statement

Following Suite 13 (`ISSUE-116`–`ISSUE-120`), Episteme now consists of four workspace packages (`episteme-contracts`, `episteme-pipeline`, `epistemetrics`, `episteme-studio`) with two opt-in plugin packages (`episteme-formal`, `episteme-worldmodel`) planned in Suite 12. Inspection of [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`.github/workflows/zensical-docs.yml`](../../.github/workflows/zensical-docs.yml), and [`.github/workflows/docker.yml`](../../.github/workflows/docker.yml) highlights three immediate CI/CD blind spots plus one upcoming toolchain split:

1. **Shared Workspace `.venv` Masks Leaf Packaging Bugs:** `ci.yml` runs a single `uv sync --frozen` across all workspace members. While AST boundary tests (`tests/architecture/test_package_boundaries.py`) and `sys.meta_path` subprocess tests guard against forbidden imports, they do not verify that building and installing `episteme-contracts` or `epistemetrics` into a standalone virtualenv (with zero workspace siblings) succeeds cleanly from `pyproject.toml` alone.
2. **Push-Only Documentation Validation:** `zensical-docs.yml` executes `uv run zensical build --clean` only on `push` to `master`, never on `pull_request`, and omits `--strict`. Broken relative links or renamed `mkdocstrings` symbols are only caught post-merge.
3. **Push-Only Docker Validation:** `docker.yml` runs only on `push` to `master` / releases / manual dispatch, so `Dockerfile` drift (such as omitting a new workspace member `COPY`) passes PR checks undetected.
4. **Heterogeneous Suite 12 Toolchains:** The 4 core packages currently run together in ~70s and should stay unified for cross-package contract regression coverage, **but** upcoming `episteme-formal` (Lean 4 / `elan` / `lake` / Z3) and `episteme-worldmodel` (`worldmodel[train]` PyTorch / PyG) cannot live inside the default `uv sync --frozen` job.

---

## 2. Target CI/CD Architecture & Deliverables

### 2.1 Keep Core Workspace Tests Unified, Add Leaf-Package Isolation Jobs
- Keep the existing unified `test` job in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) for `episteme-contracts`, `episteme-pipeline`, `epistemetrics`, `episteme-studio`, and `tests/architecture/` so cross-package contract changes always test downstream consumers together.
- Add lightweight **isolated install + pytest jobs** (triggered on changes to the respective package or `pyproject.toml`/`uv.lock`):
  - **`contracts-isolation`:** Build `packages/episteme-contracts` into an isolated `uv venv` (containing only `pydantic` + `pytest`) and run `packages/episteme-contracts/tests`.
  - **`epistemetrics-isolation`:** Build `packages/epistemetrics` into an isolated `uv venv` and run `packages/epistemetrics/tests`.

### 2.2 PR-Time Strict Docs & Docker Build Gates
- **PR Docs Gate (`ci.yml`):** Run `uv run zensical build --strict` on `pull_request` whenever `docs/**`, `zensical.toml`, `overrides/**`, `README.md`, `packages/**`, `pyproject.toml`, or `uv.lock` changes (keep GitHub Pages deployment on `master` in `zensical-docs.yml`, upgrading it to `--strict` as well).
- **PR Docker Build Check (`ci.yml` or `docker.yml`):** Run `docker/build-push-action` with `push: false` on `pull_request` when `Dockerfile`, `.dockerignore`, `pyproject.toml`, `uv.lock`, or `packages/**` changes.

### 2.3 PEP 561 `py.typed` & Static Type Checking
- Add `py.typed` marker files to `packages/episteme-contracts/src/episteme_contracts/` (and `epistemetrics`).
- Add a fast CI type-check step (`pyright` or `mypy`) starting with `episteme-contracts` and expanding to `runtime/` protocols.

### 2.4 Suite 12 Plugin CI Blueprint & Optional Independent Releases
- Define dedicated path-filtered job templates ready for Suite 12:
  - `formal-plugin`: Triggered on `packages/episteme-formal/**` and `packages/episteme-contracts/**`; sets up `elan` / Lean 4 toolchain + `.olean` cache without touching the core `test` job.
  - `worldmodel-plugin`: Triggered on `packages/episteme-worldmodel/**` and `packages/episteme-contracts/**`; validates fast CPU triage unit tests separately from `worldmodel[train]` GPU/PyG dependencies.
- Document optional tag-scoped release workflow pattern (`contracts-v*`, `epistemetrics-v*`) if leaf packages are later published independently to PyPI.

---

## 3. Acceptance Criteria

- [ ] Add `contracts-isolation` and `epistemetrics-isolation` jobs in `.github/workflows/ci.yml` verifying standalone wheel/venv installation and test execution without workspace siblings.
- [ ] Enforce `uv run zensical build --strict` on pull requests touching docs/code and upgrade `.github/workflows/zensical-docs.yml` to `--strict`.
- [ ] Add a `pull_request` Docker build-only validation job (`push: false`) covering `Dockerfile`, `pyproject.toml`, `uv.lock`, and `packages/**`.
- [ ] Add PEP 561 `py.typed` and a CI static type-checking gate (`pyright` or `mypy`) covering `episteme-contracts`.
- [ ] Document/scaffold the path-filtered job slots for Suite 12 (`episteme-formal`, `episteme-worldmodel`) while keeping the 4 core packages in a single unified cross-package test job.
