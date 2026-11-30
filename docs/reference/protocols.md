# Core Protocols & Fingerprinting Reference

Foundational abstractions and utilities underpinning the pipeline: phase runner protocols, recursive
component discovery/fingerprinting, run fingerprint functions, and the artifact dependency graph used for
cross-run invalidation diffing.

## Phase Runner Protocol

### PhaseRunner

Abstract base for all pipeline phases.

::: episteme_pipeline.protocols.phase_runner.PhaseRunner
    options:
      show_root_heading: false
      show_root_toc_entry: false

### PhaseRunner.components()

Recursively discovers the injected computational components of a phase (via `find_components`), producing
hierarchical dotted keys for method/model/engine fingerprinting.

::: episteme_pipeline.protocols.phase_runner.PhaseRunner.components
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Component Fingerprinting & Discovery

### Fingerprintable

Protocol for components that expose deterministic state for cache invalidation and run reuse.

::: episteme_contracts.fingerprint.Fingerprintable
    options:
      show_root_heading: false
      show_root_toc_entry: false

### find_components

Recursively traverses an object graph (DFS) to discover nested computational components under hierarchical
dotted paths (à la PyTorch's `nn.Module`), including `@dataclass(slots=True)` port bundles.

::: episteme_contracts.fingerprint.find_components
    options:
      show_root_heading: false
      show_root_toc_entry: false

### is_component

Predicate used by `find_components` to decide whether an attribute qualifies as a fingerprintable component.

::: episteme_contracts.fingerprint.is_component
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Run Fingerprint Functions

Deterministic SHA-256 hashing primitives shared between `episteme_contracts` and `episteme_pipeline.runs.fingerprints` used to build the
run manifest fingerprints for pre-execution phase reuse.

### stable_fingerprint

::: episteme_contracts.fingerprint.stable_fingerprint
    options:
      show_root_heading: false
      show_root_toc_entry: false

### fingerprint_existing_sources

::: episteme_pipeline.runs.fingerprints.fingerprint_existing_sources
    options:
      show_root_heading: false
      show_root_toc_entry: false

### fingerprint_structural_anchor

::: episteme_pipeline.runs.fingerprints.fingerprint_structural_anchor
    options:
      show_root_heading: false
      show_root_toc_entry: false

### fingerprint_phase_config

::: episteme_pipeline.runs.fingerprints.fingerprint_phase_config
    options:
      show_root_heading: false
      show_root_toc_entry: false

### fingerprint_phase_config_nested

::: episteme_pipeline.runs.fingerprints.fingerprint_phase_config_nested
    options:
      show_root_heading: false
      show_root_toc_entry: false

### fingerprint_method

::: episteme_pipeline.runs.fingerprints.fingerprint_method
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Artifact Dependency Graph

Fine-grained cross-run staleness detection over persisted artifacts, located in
`pipeline/artifacts/invalidate.py`.

### ArtifactDependencyGraph

::: episteme_pipeline.artifacts.invalidate.ArtifactDependencyGraph
    options:
      show_root_heading: false
      show_root_toc_entry: false

### find_stale_nodes

::: episteme_pipeline.artifacts.invalidate.find_stale_nodes
    options:
      show_root_heading: false
      show_root_toc_entry: false

### build_prior_fingerprints

::: episteme_pipeline.artifacts.invalidate.build_prior_fingerprints
    options:
      show_root_heading: false
      show_root_toc_entry: false

---

## Closed-Loop Refinement Protocols

Hexagonal ports governing top-down deficit detection and localized recovery (`episteme_pipeline/protocols/refinement.py`).

### EpistemicDeficitDetector

::: episteme_pipeline.protocols.refinement.EpistemicDeficitDetector
    options:
      show_root_heading: false
      show_root_toc_entry: false

### TheoryGuidedPremiseRecoverer

::: episteme_pipeline.protocols.refinement.TheoryGuidedPremiseRecoverer
    options:
      show_root_heading: false
      show_root_toc_entry: false

### TargetedConceptSplitter

::: episteme_pipeline.protocols.refinement.TargetedConceptSplitter
    options:
      show_root_heading: false
      show_root_toc_entry: false

### LocalizedAxiomGrounder

::: episteme_pipeline.protocols.refinement.LocalizedAxiomGrounder
    options:
      show_root_heading: false
      show_root_toc_entry: false

### TargetedRefinementPort & Coordinator

::: episteme_pipeline.protocols.refinement.TargetedRefinementPort
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_pipeline.protocols.refinement.HermeneuticRefinementCoordinator
    options:
      show_root_heading: false
      show_root_toc_entry: false
