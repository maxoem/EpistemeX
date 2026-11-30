# Artifact and Run Model

This document is the **single source of truth** for the **Artifact and Run Model** in Episteme: durable run manifests, typed artifact envelopes, dual-ID pass/sidecar overlays, persistent curation and signature ledgers, and decoupled graph projection.

The pipeline executes entirely on **durable, run-scoped research artifacts** (`episteme_contracts.artifacts`) and **first-class run manifests** (`episteme_contracts.runs`) rather than ephemeral inter-stage objects or graph-as-run-state.

---

## Core Architecture (Five-Service Persistence & Projection)

1. **Graph-Independent Execution**: Stages 1–8 and post-forward stages evaluate, hydrate, and replay offline via `JsonRunManifestStore`, `JsonArtifactStore`, `FileSystemCheckpointStore`, and `ArtifactSubgraphReader`.
2. **Reproducibility & Lineage**: Every envelope carries `ArtifactProvenance` linking back to source files, chunks, upstream artifact IDs, and pass/deficit context.
3. **Decoupled Projection**: Property-graph writes are isolated exclusively behind `ProjectionCoordinator` and `ArtifactGraphProjector`.

```mermaid
flowchart TD
    subgraph Stores ["Persistence & Context"]
        ManifestStore["JsonRunManifestStore<br/>(.pipeline_runs/run-id/manifest.json)"]
        ArtifactStore["JsonArtifactStore<br/>(.pipeline_artifacts/run-id/kind/id.json)"]
        Tracker["ManifestTracker & RunHydrationService"]
        Context["ArtifactExecutionContext<br/>(run_id, manifest, input, previous)"]
        ManifestStore --> Tracker --> Context
        ArtifactStore --> Tracker
    end

    subgraph Execution ["PhaseExecutor & PostForwardRunner"]
        InputView["Typed EpistemicStateView<br/>(e.g. Phase2ArtifactsView)"]
        Runner["PhaseRunner.run(input, context)<br/>+ PostForwardRunner (PostForwardStage)"]
        Collection["ArtifactCollection<br/>(history + latest_by_identity)"]
        InputView --> Runner --> Collection
    end

    subgraph Projection ["ProjectionCoordinator & Graph Output"]
        Projector["ArtifactGraphProjector<br/>(episteme_pipeline/projection/)"]
        Neo4j[("Optional Neo4j Projection Graph [neo4j]")]
        Collection --> ArtifactStore
        Collection --> Projector --> Neo4j
    end

    Context --> Runner
```

---

## The Run Model (`episteme_contracts/runs.py`)

Pure run schemas live in `packages/episteme-contracts/src/episteme_contracts/runs.py` (so `episteme-studio` read endpoints inspect manifests and reports without importing `episteme-pipeline`) and are persisted by `episteme_pipeline/runs/persistence.py` (`JsonRunManifestStore`).

### `RunManifest`

- **`run_id`**: Unique run identifier (e.g., `run-<uuid4>`).
- **`parent_run_id`**: Parent run identifier when resuming or reusing prior stages.
- **`status`**: Lifecycle state (`RunStatus.PLANNED`, `RUNNING`, `COMPLETED`, `FAILED`, `ABORTED`).
- **`schema_version`**: Active `SchemaConfig.version` tracking ontology/taxonomy versions.
- **`source_fingerprint` & `input_fingerprint`**: Deterministic hashes of source document paths, BibTeX files, structural anchors, and ledger state.
- **`document_fingerprints`**: Map `{document_id: sha256_hash}` tracking per-document hashes for corpus-delta hydration.
- **`curation_ledger_fingerprint`**: Deterministic hash of applied `EpistemicCurationLedger` constraints.
- **`config_snapshot` & `config_fingerprint`**: Serialized `PipelineConfig` snapshot and global hash.
- **`phase_config_fingerprints`**: Per-stage configuration hashes keyed by canonical `stage_key`.
- **`method_fingerprints` & `prompts_fingerprints`**: Component/model hashes (`Fingerprintable`) and prompt bundle hashes per stage.
- **`post_forward_lineage_fingerprints`**: `dict[str, str]` mapping each enabled `PostForwardStage.stage_key` (e.g., `"refinement"`) to its self-contained SHA-256 lineage hash computed by `PostForwardRunner`.
- **`phase_records`**: Ordered list of `RunPhaseRecord` entries across forward stages and post-forward passes.
- **`refinement_pass`**: Non-negative integer (`default=0`) recording the highest closed-loop refinement pass completed (`0` for feed-forward runs).
- **`observer_telemetry`**: Delivery counts and error snapshots captured from attached event observers.

### `RunPhaseRecord` & `RunReport`

- **`RunPhaseRecord`**: Tracks `phase_name`, `phase_ordinal` (`ordinal`), canonical `phase_key`, `status`, `started_at`/`completed_at`, `config_fingerprint`, `input_fingerprint`, `output_fingerprint`, `reused`, `input_artifact_ids`, `output_artifact_ids`, `artifact_ids`, and `refinement_pass`.
- **`RunReport`** (wrapped with `RunManifest` in `ExecutionResult`): Summarizes `status`, per-kind and per-stage `new` vs. `reused` artifact counts, `reused_phase_ordinals`, `invalidated_phase_ordinals`, `invalidation_reason`, `ArtifactReportEntry` list, and `observer_telemetry`.

---

## The Artifact Model (`episteme_contracts/artifacts.py`)

Core envelope, provenance, and identifier schemas live in `packages/episteme-contracts/src/episteme_contracts/artifacts.py`; concrete typed payload models live in `episteme_pipeline/artifacts/models.py` and are persisted via `JsonArtifactStore` (`episteme_pipeline/artifacts/store.py`).

### `ArtifactEnvelope[PayloadT]` and `ArtifactProvenance`

```python
class ArtifactProvenance(BaseModel):
    source_path: str | None = None
    source_document_id: str | None = None
    source_chunk_id: str | None = None
    upstream_artifact_ids: list[str] = Field(default_factory=list)
    notes: dict[str, str] = Field(default_factory=dict)
    refinement_pass: int = Field(default=0, ge=0)
    deficit_id: str | None = None


class ArtifactEnvelope[PayloadT = Any](BaseModel):
    artifact_id: str
    identity_key: str | None = None
    kind: ArtifactKind
    run_id: str
    phase_name: str
    method: str
    method_version: str = "v1"
    config_fingerprint: str | None = None
    dependency_fingerprint: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    provenance: ArtifactProvenance = Field(default_factory=ArtifactProvenance)
    payload: PayloadT
    metadata: dict[str, Any] = Field(default_factory=dict)
```

### Dual-ID System, Pass Overlays & Sidecar Projection

Every artifact carries two complementary identifiers (`MentionId` in `episteme_contracts/artifacts.py` additionally enforces canonical `mention::<entity_id>::<chunk_id>` formatting):

1. **`artifact_id`**: Concrete instance identifier (`artifact::<base_id>` for pass `0`; pass-scoped `artifact::<base_id>::pass<r>` for `refinement_pass = r > 0` via `episteme_pipeline/artifacts/builders.py`). Preserves complete pass history on disk and in `provenance.upstream_artifact_ids`.
2. **`identity_key`**: Stable semantic identifier across runs and passes (e.g., `linked_entity::kant_crp_space`, `theory_atom::atom_12`), defaulting to `artifact_id` when omitted.
3. **Pass Overlays (`ArtifactCollection.latest_by_identity`)**: `ArtifactCollection` maintains both the append-only `history` list and a last-write-wins `latest_by_identity` dictionary. Calling `collection.of_kind(*kinds, latest_only=True)` returns only the latest envelope per `identity_key`, so `Stage 5` entity maturation and post-forward refinement (`::pass<r>`) supersede stale representations seamlessly while leaving unaffected subgraphs untouched.
4. **Sidecar Overlays & Projection**: Post-forward stages (such as `TheoreticalEnrichmentRunner`, `ClosedLoopRefinementStage`, or opt-in verification stages emitting sidecar verdicts like `VERIFICATION_VERDICT`) attach metadata/sidecars at `ProjectionCoordinator.project_latest_overlays(artifacts, exclude_ids=upstream_ids)` without rewriting pass-0 `TheoryAtomArtifact` IDs:

```mermaid
flowchart LR
    subgraph History ["ArtifactCollection.history (Append-Only Lineage)"]
        P0["artifact::atom_12<br/>identity_key: theory_atom::atom_12<br/>refinement_pass: 0"]
        P1["artifact::atom_12::pass1<br/>identity_key: theory_atom::atom_12<br/>refinement_pass: 1, deficit_id: def_7"]
        SC["artifact::enrich_12<br/>identity_key: enrichment::cluster_3<br/>(or sidecar VERIFICATION_VERDICT)"]
    end

    subgraph Index ["latest_by_identity Resolution"]
        L1["theory_atom::atom_12 -> artifact::atom_12::pass1"]
        L2["enrichment::cluster_3 -> artifact::enrich_12"]
    end

    subgraph Proj ["ProjectionCoordinator -> ArtifactGraphProjector"]
        NODE["Neo4j :TheoryAtom Node (atom_12)<br/>Properties from Pass-1 Overlay + Sidecar Join"]
    end

    P0 -.->|"Superseded in latest view;<br/>preserved on disk"| L1
    P1 --> L1
    SC --> L2
    L1 --> NODE
    L2 -->|"Sidecar edge/property join"| NODE
```

### Payload Families (`ArtifactKind`)

| `ArtifactKind` | Payload Class | Emitting Stage | Description |
| :--- | :--- | :--- | :--- |
| `document` | `DocumentArtifact` | Stage 1 (`ingestion`) | Ingested source document with structural ToC anchor |
| `chunk` | `ChunkArtifact` | Stage 1 (`ingestion`) | Rhetorically segmented and embedded text chunks |
| `entity_mention` | `EntityMentionArtifact` | Stage 2 (`entity_discovery`) | Surface entity mentions linked to source chunks (`MentionId`) |
| `linked_entity` | `LinkedEntityArtifact` | Stage 2 / Stage 5 (`entity_maturation`) | Canonicalized, linked, and matured `L2Entity` payloads |
| `local_relation` | `LocalRelationArtifact` | Stage 2 (`entity_discovery`) | Intra-chunk `L2Triple` relations |
| `global_relation` | `GlobalRelationArtifact` | Stage 3 (`global_relations`) | Cross-chunk / cross-document `L2Triple` relations |
| `canonicalization` | `CanonicalizationArtifact` | Stage 4 (`entity_consolidation`) | Entity alias (`SAME_AS`) equivalence clusters |
| `theory_atom` | `TheoryAtomArtifact` | Stage 6 (`argument_mining`) / Stage 8 | `TheoryAtom` nodes (`modal_prior`, `equilibrium_strength`, parameters) |
| `theory_relation` | `TheoryRelationArtifact` | Stage 6 (`argument_mining`) / Stage 8 | `TheoryRelation` edges (`SUPPORTS_ARG`, `ATTACKS`, `UNDERCUTS`) |
| `fusion_decision` | `FusionDecisionArtifact` | Stage 7 (`cross_doc_fusion`) | Cross-document argument equivalence clusters |
| `theoretical_enrichment` | `TheoreticalEnrichmentArtifact` | `theoretical_enrichment` | Structuralist parameterizations, $TS_{\text{local}}$, $TS_{\text{edge}}$, $\delta^*$ |
| `epistemic_deficit` | `EpistemicDeficitArtifact` | Stage 8 / Post-Forward | Top-down deficit signals (`enthymeme_gap`, `polysemy_collision`, `ungrounded_axiom`) |

---

## Cumulative State Views & Offline Execution Services

Located in `episteme_pipeline/artifacts/execution.py`, `episteme_pipeline/artifacts/subgraph_reader.py`, and `episteme_pipeline/artifacts/checkpoint_store.py`:

- **`EpistemicStateView` Subclasses**:
  - `Phase1ArtifactsView` (`documents`, `chunks`)
  - `Phase2ArtifactsView` (cumulative L1 + canonicalized `entities`, `local_triples`, `entity_envelopes_by_id`, `entity_mentions_by_id`)
  - `Phase3ArtifactsView` (adds `global_triples` and automatically applies Stage 4 `CanonicalizationArtifact` alias merges $\pi_{L2}$, rewriting triples and dropping self-loops)
  - `Phase4ArtifactsView` (cumulative L1–L3 state; applies Stage 7 `FusionDecisionArtifact` merges $\pi_{L3}$ to expose `canonical_theory_atoms` and `canonical_theory_relations`)
  - `TheoreticalEnrichmentArtifactsView` (`enrichments`)
  - `EpistemicDeficitArtifactsView` (full L1–L4 state + active `epistemic_deficits`, isolated from forward views so `WorkflowDAG` remains acyclic)
  - Each view tracks `consumed_artifact_ids` for `RunPhaseRecord.input_artifact_ids`.
- **`ArtifactSubgraphReader` (`GraphReader`)**: Exposed via `view.to_graph_reader()`, providing deterministic in-memory 1-hop/k-hop neighborhood queries, vector search, and entity lookups with zero database dependencies.
- **`FileSystemCheckpointStore` (`PhaseCheckpointStore`)**: Atomic JSON WAL checkpoints (`.json.tmp` + `Path.replace`) under `<artifacts_dir>/_checkpoints/` keyed by `(phase_key, lineage_fingerprint)` to isolate concurrent or alternating runs.

---

## Persistent Constraint & Signature Ledgers (Single Source of Truth)

Episteme persists human-in-the-loop (HITL) and formal-symbol commitments as immutable, versioned contracts in `episteme_contracts` so domain adjudications survive incremental re-runs and post-forward refinement loops:

### 1. `EpistemicCurationLedger` (`episteme_contracts/curation.py`)

Loaded from `PipelineInput.curation_ledger_path` or `PipelineInput.curation_ledger`, and fingerprinted into `RunManifest.curation_ledger_fingerprint`:

- **`must_link_entities` & `cannot_link_entities`**: Axiomatic entity merge/separation constraints (`is_must_link()`, `is_cannot_link()`). During `ClosedLoopRefinementStage`, `ConceptionConceptSplitter` emits `cannot_link_entities` pairs so Stage 4 (`entity_consolidation`) never re-collapses split sense entities.
- **`relation_overrides` (`RelationOverride`)**:
  - `apply_to_triples(...)` (Stages 2 & 3): suppresses `REJECTED` edges, mutates predicates/confidences, and injects curated `L2Triple`s.
  - `apply_to_theory_relations(...)` (Stages 6 & 8): suppresses `REJECTED` relations, reconstructs `TheoryRelation` to re-run `@model_validator` weight/polarity invariants (preserving `inferential_warrant` only when `relation_type` and polarity are unchanged), and injects curated edges.
- **`modality_overrides` (`apply_to_theory_atoms`)**: Locks expert-adjudicated base acceptability priors $\tau_0(a)$ (`modal_prior`) with `resolver_type = "curation_ledger_override"`.

### 2. `FormalSignatureLedger` (`episteme_contracts/signatures.py`)

Immutable, entity-anchored formal signature registry designed as a held-out Trusted Computing Base (TCB) for opt-in neuro-symbolic verification plugins:

- **`FormalSignatureEntry`**: Binds `(entry_id, entity_id, conception_id, symbol_name, lean_type, definition, provenance)` where `provenance` is `"human_verified"`, `"hybrid_reviewed"`, or `"machine_draft"`.
- **`FormalSignatureAmendment`**: Audited non-weakening signature proposals (`amendment_id`, `entry_id`, `new_lean_type`, `new_definition`, `counterexample_ref`, `preserves_reachability`, `approved`).
- **`FormalSignatureLedger`**: Monotonically versioned container (`version: int`, `entries`, `amendments`) exposing `entries_for_entity(entity_id)` and `load_from_path(path)`.

---

## Graph Projection & Decoupling

Located in `episteme_pipeline/projection/artifact_projector.py` and `episteme_pipeline/projection/theorynet_projector.py`:

1. **Zero Direct Runner Writes**: Stage runners never receive `projection_graph`. All graph mutations flow through `ProjectionCoordinator` -> `ArtifactGraphProjector` (`batch_size=500`).
2. **Topological Batch Projection**: `ArtifactGraphProjector` resolves `latest_only=True` per `identity_key` and projects **Nodes before Edges** (`DOCUMENT`, `CHUNK`, `LINKED_ENTITY`, `THEORY_ATOM`, and reified `:TheoryInference` nodes first; `ENTITY_MENTION`, `LOCAL_RELATION`, `GLOBAL_RELATION`, `CANONICALIZATION`, and `THEORY_RELATION` edges second).
3. **Hydration Re-Projection**: Reused upstream artifacts hydrated by `RunHydrationService` are bulk-projected before downstream invalidated stages execute.
4. **Dual Projection Services**: `ArtifactGraphProjector` handles property-graph serialization; `TheoryNetProjector` materializes canonicalized L3 `TheoryAtom`/`TheoryRelation` views into $\mathcal{G}_{\text{TheoryNet}}$ and solves continuous D-QBAF equilibrium.

| Artifact Payload | Graph Mutation Target | Labels / Rel Types | Key Projected Properties |
| :--- | :--- | :--- | :--- |
| `DocumentArtifact` | Node (Batched) | `:Document` | `document_id`, `title`, `source_path`, `toc_structure`, `document_summary`, `global_thesis` |
| `ChunkArtifact` | Node (Batched) | `:Chunk` | `chunk_id`, `text`, `document_id`, `chapter_id`, `sequence_index`, `token_count`, `embedding` |
| `EntityMentionArtifact` | Edge (Batched) | `(:Entity)-[:EXTRACTED_FROM]->(:Chunk)` | `entity_type`, `surface_form`, `textual_envelope`, `confidence` |
| `LinkedEntityArtifact` | Node (Batched) | `:<entity_type>` / `:Entity` | `entity_id`, `name`, `description`, `textual_envelope`, `is_mature`, `confidence`, `conceptions` |
| `LocalRelationArtifact` | Edge (Batched) | `(:Entity)-[:<PREDICATE> {scope: "local"}]->(:Entity)` | `confidence`, `source_chunk_id` |
| `GlobalRelationArtifact` | Edge (Batched) | `(:Entity)-[:<PREDICATE> {scope: "global"}]->(:Entity)` | `confidence`, `supporting_chunk_ids` |
| `TheoryAtomArtifact` | Node (Batched) | `:TheoryAtom` | `component_id`, `text`, `component_type`, `modal_prior`, `local_tenability`, `equilibrium_strength`, `parameters`, `measurements`, `tenability` |
| `TheoryRelationArtifact` | Edge / Reified Node + Edges | `(:TheoryAtom)-[:<REL_TYPE>]->(:TheoryAtom)` or `:TheoryInference` (`:HAS_PREMISE` / `:CONCLUDES`) | `scope`, `confidence`, `weight`, `edge_tenability`, `t_norm` |
| `CanonicalizationArtifact` | Edge (Batched) | `(:Entity)-[:SAME_AS]->(:Entity)` | `confidence: 1.0`, `source: "phase3b_consolidation"` |
| `FusionDecisionArtifact` | View-Canonicalized No-Op | — | Equivalence clusters applied by `Phase4ArtifactsView` |
| `TheoreticalEnrichmentArtifact` | Edge Metadata Patch | — | Updates `edge_tenability` on projected `TheoryRelation` items before batch flush |
| `EpistemicDeficitArtifact` | Explicit No-Op | — | Audit/coordination signal (not materialized as domain nodes) |

---

## Execution Configuration & Related Docs

For `ExecutionConfig` persistence and reuse toggles (`runs_dir`, `artifacts_dir`, `persist_run_manifests`, `project_artifacts_to_graph`, `allow_phase_reuse`, `allow_artifact_hydration`), see [Configuration Reference](../reference/config.md).

- **Caching, Fingerprinting & Delta Hydration**: [Invalidation and Resume](invalidation_and_resume.md)
- **Runtime Orchestration**: [Pipeline Architecture](pipeline_architecture.md)
- **Contract Reference**: [episteme-contracts Reference](../reference/contracts.md) | [Artifacts Reference](../reference/artifacts.md)
- **ADRs**: [ADR-0014](../adr/0014-deterministic-identity-diffing-and-progression-workbench.md), [ADR-0021](../adr/0021-incremental-corpus-evolution-and-persistent-hitl-constraint-ledger.md), [ADR-0024](../adr/0024-closed-loop-hermeneutic-refinement.md)
