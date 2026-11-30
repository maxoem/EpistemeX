# Invalidation and Resume

This document is the **single source of truth** for Episteme's caching, deterministic fingerprinting, pre-execution stage reuse, self-contained `PostForwardStage` lineage hashing, corpus-delta hydration (`ArtifactHydrator`), and cross-run `ArtifactDependencyGraph` diffing.

*For `RunManifest`, `ArtifactEnvelope`, pass-scoped `::pass<r>` overlays, and `EpistemicCurationLedger` / `FormalSignatureLedger` schemas, see [Artifact and Run Model](artifact_run_model.md).*

---

## Architectural Overview

Invalidation operates across two complementary layers owned by `ManifestTracker` (`episteme_pipeline/runtime/manifest_tracker.py`), `RunHydrationService` (`episteme_pipeline/runtime/hydration_service.py`), and `ArtifactDependencyGraph` (`episteme_pipeline/artifacts/invalidate.py`):

1. **Pre-Execution Stage Reuse (`ManifestTracker.choose_reuse_source`)**:
   Evaluated before execution starts. Compares the current `RunManifest` fingerprints (sources, ledger, schema, stage configs, methods, prompts) against the parent or latest completed run to determine which upstream `WorkflowDAG` nodes can be hydrated without recomputation.
2. **Self-Contained Post-Forward Caching (`PostForwardRunner.compute_stage_lineage_fingerprint`)**:
   Evaluated per enabled `PostForwardStage` after the forward DAG completes, comparing `RunManifest.post_forward_lineage_fingerprints[stage_key]`.
3. **Post-Execution / Cross-Run Diffing (`ArtifactDependencyGraph`)**:
   Constructs a DAG over semantic `identity_key` nodes from persisted `provenance.upstream_artifact_ids` to pinpoint exact stale artifacts across experimental runs.

```mermaid
flowchart TD
    subgraph PreExec ["1. Pre-Execution Reuse (ManifestTracker.choose_reuse_source)"]
        ManifestCurrent["Current RunManifest<br/>(Sources, Configs, Methods, Prompts, Ledger)"]
        ManifestPrior["Prior RunManifest<br/>(parent_run_id or latest completed)"]
        Compare{"Topological DAG &<br/>Fingerprint Diff"}
        Decision["InvalidationDecision<br/>(reused_phase_ordinals, invalidated_phase_ordinals)"]
        Hydrate["RunHydrationService.hydrate_previous_collection()<br/>(Parent-chain load and deduplication)"]
        ManifestCurrent --> Compare
        ManifestPrior --> Compare
        Compare --> Decision --> Hydrate
    end

    subgraph PostExec ["2. Cross-Run Artifact Diffing (ArtifactDependencyGraph)"]
        ArtsCurrent["Current Artifacts"]
        ArtsBaseline["Baseline Artifacts"]
        DAG["ArtifactDependencyGraph<br/>(Nodes = identity_key, Edges = provenance)"]
        Stale["find_stale_nodes()<br/>(Structural Diff + Dependency Fingerprints)"]
        DiffReport["Stage / Kind Staleness Map"]
        ArtsCurrent --> DAG --> Stale --> DiffReport
        ArtsBaseline --> Stale
    end
```

---

## Run & Resumption Entry Points (`Pipeline`)

The `Pipeline` facade (`packages/episteme-pipeline/src/episteme_pipeline/pipeline.py`) exposes three execution modes and one diagnostic diffing method:

### 1. Standard Execution with Automated Reuse (`Pipeline.run`)

```python
async def run(
    self,
    input: PipelineInput,
    run_id: str | None = None,
    parent_run_id: str | None = None,
) -> ExecutionResult: ...
```

Builds the initial `RunManifest` via `ManifestTracker.build_manifest()`, invokes `ManifestTracker.choose_reuse_source(manifest)`, hydrates reused upstream stages via `RunHydrationService.hydrate_previous_collection()`, and executes only invalidated stages.

### 2. Canonical Stage-Key Resumption (`Pipeline.run_from_stage`)

```python
async def run_from_stage(
    self,
    stage_key: str,
    input: PipelineInput | None = None,
    run_id: str | None = None,
    parent_run_id: str | None = None,
) -> ExecutionResult: ...
```

Resumes execution at a canonical `WorkflowDAG` `stage_key` (`"ingestion"`, `"entity_discovery"`, `"global_relations"`, `"entity_consolidation"`, `"entity_maturation"`, `"argument_mining"`, `"cross_doc_fusion"`, `"theorynet_equilibrium"`, or registered DAG extension key). Raises `ValueError` if `stage_key` is not in `self.workflow`, recovers source inputs from the prior manifest when `input` is `None`, reuses completed upstream stages, and re-executes from `stage_key` onward.

### 3. Explicit Run Resumption (`Pipeline.resume_from_run`)

```python
async def resume_from_run(
    self,
    run_id: str,
    input: PipelineInput,
    from_stage: str | None = None,
) -> ExecutionResult: ...
```

Resumes explicitly from a historical `run_id`, reusing all stages preceding `from_stage` (defaulting to the first workflow stage) and invalidating from `from_stage` onward.

---

## Deterministic Fingerprinting System

Fingerprinting spans two strictly layered modules:

### 1. Contract Primitives (`episteme_contracts/fingerprint.py`)

Pure stdlib + Pydantic utilities shared across the entire workspace:

- **`stable_fingerprint(value)`**: Canonical JSON serialization (`sort_keys=True`, `separators=(",", ":")`) hashed with SHA-256.
- **`Fingerprintable` & `NonFingerprintable` / `FingerprintExcluded`**: Protocols separating computational components whose state affects output (LLMs, calibrators, extractors, stages) from write-only telemetry/trajectory sinks (`is_fingerprint_excluded() == True`) that must never bust caches.
- **Dataclass- & Slot-Safe `find_components(root)`**: Uses `extract_public_attributes(root)` to traverse `__dict__`-backed objects, `@dataclass(slots=True)` port bundles (`dataclasses.fields(root)`), `__slots__` classes, lists, tuples, and dicts via DFS—without calling `getattr`—generating dotted component paths (e.g., `argument_mining.arc_classifier.decision_engine`).

### 2. Pipeline Input, Config & Method Helpers (`episteme_pipeline/runs/fingerprints.py`)

- **Corpus & Document Fingerprints**: `fingerprint_existing_sources()` hashes file stat metadata + SHA-256 contents; `compute_document_fingerprints()` records per-document SHA-256 hashes in `RunManifest.document_fingerprints` for delta detection; `fingerprint_structural_anchor()` hashes ToC anchor metadata; `fingerprint_curation_ledger()` hashes active `EpistemicCurationLedger` constraints.
- **Stage-Config Fingerprints**: `fingerprint_phase_config()` and `fingerprint_phase_config_nested()` hash Pydantic stage configs into `RunManifest.phase_config_fingerprints[stage_key]` and `config.<field>` leaf keys.
- **Method & Prompt Fingerprints**: `fingerprint_method()` hashes `Fingerprintable` components discovered by `PhaseRunner.components()` (`find_components(self)`); `StructuredPromptBundle.fingerprint()` records prompt templates, criteria, and provider metadata per stage.
- **Schema Version**: `RunManifest.schema_version` tracks `SchemaConfig.version`.

---

## Pre-Execution DAG Reuse (`ManifestTracker.choose_reuse_source`)

When `config.execution.allow_phase_reuse = True`, `ManifestTracker.choose_reuse_source()` evaluates reuse along `WorkflowDAG`:

1. **Topological Dependency Resolution**: Dependencies come from `WorkflowDAG.dependencies()` (`reads_kinds` / `writes_kinds` or explicit `runner.dependencies`). Appending independent stages or modifying downstream parameters never invalidates completed upstream stages.
2. **Completion & Input Checks**: Prior nodes must have `RunStatus.COMPLETED`. If `prior.input_fingerprint != current.input_fingerprint`, `ManifestTracker` distinguishes:
   - `source-changed:incremental`: Every entry in `prior.document_fingerprints` still matches `current.document_fingerprints` (pure additions $\mathcal{D}_{t+1} = \mathcal{D}_t \cup \Delta D$), allowing stages 1, 2, 3, and 6 to run in delta mode via `ArtifactHydrator`.
   - `source-changed`: Existing documents changed or anchors shifted.
3. **Config, Method, Prompt & Ledger Diff**: A node invalidates if its `phase_config_fingerprints[stage_key]`, its `method_fingerprints`, its `prompts_fingerprints`, or `curation_ledger_fingerprint` changed.
4. **Transitive Propagation**: Invalidating node $p$ invalidates all descendants in `WorkflowDAG`.
5. **Parent-Chain Hydration**: `RunHydrationService.hydrate_previous_collection()` walks `run_id -> parent_run_id -> ...` nearest-first and deduplicates inherited envelopes into a cumulative `ArtifactCollection`.

---

## Self-Contained `PostForwardStage` Lineage Hashing

Post-forward stages run after the forward DAG via `PostForwardRunner.run_stages()`. Rather than scraping `manifest.method_fingerprints` by string prefix (which misses shared port bundles or nested components), `PostForwardRunner.compute_stage_lineage_fingerprint()` hashes each stage directly from its own object graph and config:

```python
stable_fingerprint({
    "stage_key": stage.stage_key,
    "input_fingerprint": manifest.input_fingerprint,
    "stage_fingerprint": stage.fingerprint(),
    "component_fingerprints": ManifestTracker.component_fingerprints_for(stage),  # find_components(stage)
    "config_fingerprint": stage.config_fingerprint(config),
    "upstream_fingerprint": ManifestTracker.fingerprint_collection(upstream_collection),
})
```

- Stored under `RunManifest.post_forward_lineage_fingerprints[stage_key]`.
- On a cache hit (`allow_phase_reuse` + `allow_artifact_hydration` + `COMPLETED` prior stage records + matching `post_forward_lineage_fingerprints[stage_key]` and `phase_config_fingerprints[stage_key]`), `PostForwardRunner` hydrates the stage's delta artifacts via `RunHydrationService` and projects latest overlays without re-running the stage.
- Write-only sinks implementing `NonFingerprintable` / `FingerprintExcluded` attached inside shared extension bundles are automatically skipped by `find_components(stage)`.

---

## Declarative Intra-Stage Corpus-Delta Hydration (`ArtifactHydrator`)

Located in `episteme_pipeline/artifacts/execution.py`. When a corpus grows incrementally ($\mathcal{D}_{t+1} = \mathcal{D}_t \cup \Delta D$) and a stage's config/methods remain unchanged (`is_phase_unchanged`), stage runners invoke `context.hydrator(phase_key, phase_name)` to retain unchanged work while isolating delta items:

```mermaid
flowchart TD
    subgraph Scope ["IncrementalRetentionScope.from_context()"]
        DocFP["Compare document_fingerprints"] --> UnchangedDocs["unchanged_doc_ids"]
        UnchangedDocs --> UnchangedChunks["unchanged_chunk_ids"]
        UnchangedChunks --> EntityScope["unmodified_prior_entity_chunks<br/>(Entities whose chunks are all unchanged)"]
    end

    subgraph Hydrators ["ArtifactHydrator Retention Invariants"]
        UnchangedDocs --> H1["hydrate_phase1() (Stage 1)<br/>Retain Doc & Chunk envelopes; return delta_source_paths"]
        UnchangedChunks --> H2["hydrate_phase2() (Stage 2)<br/>Prune zombie entities & dangling triples; return delta_chunks"]
        EntityScope --> H3["hydrate_phase3() (Stage 3)<br/>Enforce bidirectional chunk equality; return delta_candidates"]
        UnchangedChunks --> H4["hydrate_phase4() (Stage 6)<br/>Retain unchanged TheoryAtoms & local relations; return delta_chunks"]
    end
```

- **Stage 1 (`hydrate_phase1`)**: Copies `DocumentArtifact` and `ChunkArtifact` envelopes for `unchanged_doc_ids` with the new `run_id`, returning `Phase1HydrationResult(delta_source_paths, retained_artifacts)`.
- **Stage 2 (`hydrate_phase2`)**: Prunes entities lacking any mentions in `unchanged_chunk_ids` ("zombie" entities) and drops local triples whose endpoints or `source_chunk_id` did not survive, returning `Phase2HydrationResult`.
- **Stage 3 (`hydrate_phase3`)**: Classifies an entity as `prior_only` iff `frozenset(e.source_chunk_ids) == unmodified_prior_entity_chunks[e.id]`, skipping pairs where both endpoints are `prior_only` and forcing re-evaluation whenever either entity gained or lost mentions (`Phase3HydrationResult`).
- **Stage 6 (`hydrate_phase4`)**: Retains `TheoryAtom` components and local argument relations originating in `unchanged_chunk_ids`, returning `Phase4HydrationResult`.

*For how `EpistemicCurationLedger` constraints and `ClosedLoopRefinementStage` `::pass<r>` overlays integrate with incremental runs without invalidating unaffected subgraphs, see [Artifact and Run Model](artifact_run_model.md).*

---

## Cross-Run Dependency Graph Diffing (`ArtifactDependencyGraph`)

Located in `episteme_pipeline/artifacts/invalidate.py` and exposed via `Pipeline.diff_artifacts(run_id, baseline_run_id) -> dict[str, list[str]]`:

1. **Dual-Key Resolution**: Resolves raw `artifact_id` entries in `provenance.upstream_artifact_ids` into semantic `identity_key` edges.
2. **Topological Ordering**: `dag.topsort()` executes Kahn's algorithm over `identity_key` nodes and detects provenance cycles.
3. **Staleness Propagation (`find_stale_nodes`)**: Marks an `identity_key` stale if it is missing from `prior_fps`, has a mismatched `dependency_fingerprint`, diverged structurally in upstream edges, or transitively depends on a stale upstream node.

---

## Related Documentation

- **State, Overlays & Ledgers**: [Artifact and Run Model](artifact_run_model.md)
- **Runtime Orchestration**: [Pipeline Architecture](pipeline_architecture.md)
- **Workspace & Ports**: [System Architecture Overview](overview.md)
- **ADRs**: [ADR-0014](../adr/0014-deterministic-identity-diffing-and-progression-workbench.md), [ADR-0021](../adr/0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md), [ADR-0024](../adr/0024-closed-loop-hermeneutic-refinement.md)
