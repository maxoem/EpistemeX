# [ISSUE-123] Self-Contained `PostForwardStage` Lineage Hashing & Consolidation of Post-Core Extension Mechanisms

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-123` |
| **Domain / Category** | `13-Core Architecture & Docs Refactoring` (Wave 2 — Runtime Correctness, Extension Ports & `PipelineBuilder`) |
| **Target Package(s)** | `packages/episteme-pipeline` (`protocols/post_forward.py`, `runtime/post_forward_runner.py`, `runtime/manifest_tracker.py`, `runtime/ports.py`, `runtime/builder.py`, `runtime/pipeline_factory.py`) |
| **Priority** | **High** (Prevents Silent Cache-Invalidation Bug Blocking Suite 12 `ISSUE-111` & `ISSUE-115`) |
| **Status** | `Implemented` |
| **Roadmap Horizon** | Horizon 1 & 2 |
| **Prerequisites** | [ISSUE-117](ISSUE-117-execution-engine-decomposition-and-post-forward-stage-port.md) (`Implemented`), [ISSUE-118](ISSUE-118-pipeline-builder-typed-port-bundles-and-component-discovery.md) (`Implemented`) |
| **Downstream Blocked** | [ISSUE-111](../../12-neuro-symbolic-world-models-and-lean/ISSUE-111-core-epistemic-commit-interceptor-and-operator-algebra.md), [ISSUE-115](../../12-neuro-symbolic-world-models-and-lean/ISSUE-115-epistemic-node-router-and-programmatic-empirical-world-models.md) |
| **Governing ADR & Plan** | [ADR-0026 Proposal](ADR-0026-PROPOSAL-contract-first-workspace-modular-runtime-and-systems-first-framing.md) \| [Execution Plan (`WP-8`)](EXECUTION-PLAN.md) |

---

## 1. Architectural Problem Statement

Inspection of [`post_forward_runner.py`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/post_forward_runner.py), [`ports.py`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/ports.py), [`builder.py`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/builder.py), and [`pipeline_factory.py`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/pipeline_factory.py) exposes two runtime defects that must be fixed before Suite 12 attaches verification and operationalization stages:

1. **Silent Cache-Invalidation Hazard in `PostForwardRunner` & Untyped `extensions`:**
   - [`PostForwardRunner.compute_stage_lineage_fingerprint()`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/post_forward_runner.py#L92-L136) constructs a stage's cache key by filtering global `manifest.method_fingerprints` with string-prefix heuristics (`k.startswith((f"{stage_key}.", f"extensions.{stage_key}.", "decision_engine."))`).
   - Meanwhile, [`PipelineBuilder.with_extension(key: str, bundle: Any)`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/builder.py#L125-L141) accepts untyped `dict[str, Any]` entries.
   - In Suite 12, two separate `PostForwardStage` implementations (`stage_key = "formal_verification"` and `stage_key = "empirical_operationalization"`) share a single `"verification"` extension bundle (`VerificationPorts`). Because `"extensions.verification.*"` matches **neither** `f"extensions.{stage_key}."` prefix, modifying the Lean 4 evaluator, `EpistemicNodeRouter`, or `EmpiricalOperationalizer` inside `VerificationPorts` will **silently fail to invalidate** downstream `PostForwardStage` caches!
2. **Three Overlapping Post-Core Extension Mechanisms & Ordering Contradiction:**
   - [`RefinementPorts`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/ports.py#L106-L128) exposes three separate extension hooks simultaneously: `extra_phases: Sequence[PhaseRunner]`, `post_processors: Sequence[PhaseRunner]`, and `post_forward_stages: Sequence[PostForwardStage]`.
   - [`ports.py#L116`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/ports.py#L116) documents `extra_phases` as *"appended before post-processors"*, whereas [`PipelineFactory.build_phases()`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/pipeline_factory.py#L953-L957) appends `post_processors` *before* `extra_phases`, and `WorkflowDAG` treats both identically as `WorkflowNode`s.
   - Furthermore, `TheoreticalEnrichmentRunner` sits awkwardly in both worlds—appended as a `WorkflowDAG` `PhaseRunner` yet also injected into `ClosedLoopRefinementCoordinator` to re-run inside post-forward cycles.

---

## 2. Target Architecture & Deliverables

### 2.1 Self-Contained `PostForwardStage` Lineage Fingerprinting
Update [`PostForwardStage`](../../../packages/episteme-pipeline/episteme_pipeline/protocols/post_forward.py#L19-L75) and [`PostForwardRunner`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/post_forward_runner.py) so every stage owns its own dependency discovery directly—never scraping `manifest.method_fingerprints` by key prefix:

```python
@runtime_checkable
class PostForwardStage(Fingerprintable, Protocol):
    @property
    def stage_key(self) -> str: ...

    def is_enabled(self, config: PipelineConfig) -> bool: ...

    def config_fingerprint(self, config: PipelineConfig) -> str | None:
        """Return deterministic hash of the config section(s) governing this stage."""
        ...

    async def run(
        self,
        collection: ArtifactCollection,
        context: ArtifactExecutionContext,
    ) -> ArtifactCollection: ...
```

- `PostForwardRunner.compute_stage_lineage_fingerprint(...)` takes the `stage: PostForwardStage` instance directly and computes:
  - `stage_fingerprint = stage.fingerprint()`
  - `component_fingerprints = ManifestTracker.component_fingerprints_for(stage)` (using dataclass-safe `find_components(stage)` recursively over all injected bundles/collaborators bound on `stage`)
  - `config_fingerprint = stage.config_fingerprint(self.config)`
  - `upstream_fingerprint = ManifestTracker.fingerprint_collection(upstream_collection)`
- Write-only replay sinks (such as Suite 12's `VerificationTrajectorySink`) remain non-`Fingerprintable`, so `find_components(stage)` naturally excludes them without ad-hoc allowlists.

### 2.2 Typed Extension Registration & Direct Collaborator Injection
- Define a narrow `ExtensionBundle` marker or require `bundle: Fingerprintable | Any` with dataclass traversal on `PipelineBuilder.with_extension(key: str, bundle: Any)` so bundles wired into `PipelineBuilder` are passed explicitly to the stages/runners that consume them rather than relying on global string keys in `ManifestTracker`.

### 2.3 Consolidate Post-Core Extensions to Two Orthogonal Primitives (`[NO LEGACY]`)
Eliminate the overlapping `extra_phases` / `post_processors` / `post_forward_stages` triad on `RefinementPorts`:
1. **Keep `RefinementPorts` Strictly Scoped:** Retain only `deficit_detector` and `refinement_coordinator` on [`RefinementPorts`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/ports.py#L106-L128).
2. **Expose Two Orthogonal Builder Hooks on [`PipelineBuilder`](../../../packages/episteme-pipeline/episteme_pipeline/runtime/builder.py):**
   - `with_dag_stages(stages: Sequence[PhaseRunner[Any]]) -> PipelineBuilder`: appends strictly acyclic `PhaseRunner` nodes to `WorkflowDAG`, ordered topologically via `reads_kinds` / `writes_kinds`.
   - `with_post_forward_stages(stages: Sequence[PostForwardStage]) -> PipelineBuilder`: registers ordered iterative overlay or sidecar stages executed by `PostForwardRunner` after the forward DAG completes.
3. **Unify `TheoreticalEnrichmentRunner` Execution:** Wrap or align `TheoreticalEnrichmentRunner` cleanly with the `PostForwardStage` / `WorkflowDAG` split so forward DAG stages (`Stage 1`–`Stage 8`) and post-forward enrichment/refinement/verification share one clear execution boundary.

---

## 3. Acceptance Criteria

- [x] `PostForwardStage` defines `config_fingerprint(self, config: PipelineConfig) -> str | None`, and `PostForwardRunner.compute_stage_lineage_fingerprint()` computes lineage deterministically from `stage.fingerprint()` + `find_components(stage)` + `stage.config_fingerprint(config)` with zero string-prefix scraping of `manifest.method_fingerprints`.
- [x] Add a deterministic regression test proving two distinct `PostForwardStage` instances sharing one frozen `@dataclass(slots=True)` extension bundle both invalidate their `post_forward_lineage_fingerprints` when a nested `Fingerprintable` component inside the shared bundle changes, while ignoring non-`Fingerprintable` write-only sinks.
- [x] Remove `extra_phases`, `post_processors`, and `post_forward_stages` from `RefinementPorts` (`[NO LEGACY]`) and introduce `PipelineBuilder.with_dag_stages(...)` and `PipelineBuilder.with_post_forward_stages(...)`.
- [x] Update all callers/tests across `episteme-pipeline` and `episteme-studio` and verify `rtk uv run pytest` passes with zero regressions.
