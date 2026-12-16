# [ISSUE-174] `GraphValidator` Hexagonal Boundary Violations, Cypher Injection, Divergent Paths & Unwired Lifecycle

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-174` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Pipeline Architecture, Security & Lifecycle |
| **Target Package(s)** | `packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py`, `packages/episteme-pipeline/src/episteme_pipeline/runtime/` |
| **Priority** | **Critical** *(Raw Cypher interpolation vulnerability, private-attribute coupling, silent Neo4j false negatives, and unwired pipeline execution)* |
| **Status** | `Resolved` |
| **Introduced In** | Commit `f7edc6b` (`feat(studio): redesign ontology contextual inspector and TBox workspace (ISSUE-171)`) |
| **Related Issues** | [ISSUE-170](archive/ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md), [ISSUE-175](ISSUE-175-graph-validator-domain-semantics-and-epistemic-scoping-errors.md) |

---

## 1. Problem Statement

The rewrite of [`GraphValidator`](../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py) in commit `f7edc6b` violates multiple core invariants in `AGENTS.md §2` and `docs/architecture/design_patterns_and_standards.md`:

1. **Cypher injection via unvalidated `SchemaConfig` relation interpolation (`validation.py:551-557`, `582-588`):**
   - `check_direct_disjointness` and `check_transitive_disjointness` construct raw Cypher queries via `pos_cypher = "|".join(pos_types)` and `f"MATCH (a)-[r1:{pos_cypher}]->(b)"`.
   - Because `SchemaConfig` is user-editable via Studio's Ontology workbench, unvalidated relation names containing spaces, colons, brackets, or Cypher syntax directly break or inject into Neo4j queries.
2. **Hexagonal boundary and private-encapsulation violations (`design_patterns_and_standards.md §3.1`, `AGENTS.md §2`):**
   - `_InMemoryGraphLike` (`validation.py:65-70`) inspects private attributes (`_entities`, `_triples`, `_theory_atoms`, `_theory_relations`) of `InMemoryGraphStore` instead of using the public `GraphReader` port (`get_entities()`, `get_all_entity_triples()`, `get_theory_atoms()`, `get_all_theory_relations()`).
   - `_Neo4jSessionStore` (`validation.py:73-75`) depends on private `_session()`.
   - `_extract_graph_records` (`validation.py:180`) calls private `target._l3_atoms_and_relations()` on `EpistemicStateView` and handles `EpistemicStateView`, `TheoryNet`, `_InMemoryGraphLike` via ad-hoc `isinstance` branching (`design_patterns_and_standards.md §1`).
3. **Divergent execution paths and silent false-negative trap (`design_patterns_and_standards.md §5.4`):**
   - Calling `GraphValidator(neo4j_store, schema).validate_state()` silently returns `[]` because `_extract_graph_records` does not extract from `_Neo4jSessionStore` and falls through to empty `nodes, edges`.
   - Conversely, the async `check_*` methods (`check_direct_disjointness`, `check_transitive_disjointness`, `check_type_constraints`) diverge completely between Neo4j and offline mode:
     - Neo4j returns ad-hoc Cypher record dicts (e.g. `source`, `target`, `support_depth`) whereas offline returns `ValidationViolationDetected.model_dump(mode="json")`.
     - Neo4j ignores `validation_policies` (`enabled` / `severity`), ignores `schema.disjoint_relations`, never emits `ValidationViolationDetected` events, and lacks rules 4–6 (`functional_cardinality`, `inverse_symmetry`, `domain_range_conformance`).
4. **Dead / unwired runtime integration & SRP / path-traversal defect (`validation.py:500-533`):**
   - `GraphValidator` and `persist_violations_to_run` have **zero callers** in `episteme_pipeline` outside `tests/test_graph_validator.py`. Neither `ArtifactExecutionEngine`, `PostForwardRunner`, nor `Pipeline` executes validation or writes `validation_violations.json` during real runs — leaving Studio's `GET /api/engine/ontology/violations` reading non-existent files unless events were emitted elsewhere.
   - `persist_violations_to_run` performs direct `Path(runs_dir) / run_id` filesystem I/O inside `graph/validation.py` without `run_id` sanitization/containment checks or using `ArtifactStore`/`ManifestStore` ports.
5. **Constructor hygiene & missing `Fingerprintable` (`AGENTS.md §2`, `design_patterns_and_standards.md §3.1`):**
   - `GraphValidator.__init__` overloads the first positional parameter (`if isinstance(store, SchemaConfig) and schema is None:`), breaking clean typed DI.
   - `GraphValidator` does not implement `Fingerprintable` (`fingerprint()`), preventing `find_components()` discovery if wired as a pipeline stage/gate.

---

## 2. Target Changes & Deliverables

1. **Depend strictly on public ports (`GraphReader` / typed snapshot) and unify execution paths:**
   - Remove `_InMemoryGraphLike`, `_Neo4jSessionStore`, and private `_l3_atoms_and_relations()` access.
   - Make `GraphValidator` operate over a single normalized graph snapshot loaded via `GraphReader` (async) or a public `EpistemicStateView` / `TheoryNet` adapter so Neo4j, `InMemoryGraphStore`, and `EpistemicStateView` evaluate the exact same 6 rules, policies, severities, and event emissions (`design_patterns_and_standards.md §5.4`).
2. **Eliminate Cypher injection if any Cypher query remains:**
   - Validate relation/label identifiers against a strict safe-identifier pattern or filter `type(r) IN $pos_types` via parameterized Cypher lists instead of string-interpolating `pos_cypher` / `neg_cypher`.
3. **Wire validation into the pipeline runtime via ports:**
   - Integrate `GraphValidator` (implementing `Fingerprintable` and clean `__init__(self, schema: SchemaConfig, ...)`) into a `PostForwardStage` / `EpistemicQualityGate` or `ArtifactExecutionEngine` hook, and route persistence through `ArtifactStore` / run-storage ports (removing raw `Path(runs_dir) / run_id` I/O from `graph/validation.py`).

---

## 3. Acceptance Criteria

- [x] Zero private attribute/method accesses (`_entities`, `_triples`, `_theory_atoms`, `_theory_relations`, `_session`, `_l3_atoms_and_relations`) in `graph/validation.py`.
- [x] Zero unparameterized Cypher string interpolation of `SchemaConfig` identifiers.
- [x] Single unified validation path producing identical `ValidationViolationDetected` contracts across `EpistemicStateView`, `TheoryNet`, `InMemoryGraphStore`, and Neo4j `GraphReader`.
- [x] `GraphValidator` implements `Fingerprintable`, uses unambiguous constructor injection, and is wired into pipeline execution / post-forward lifecycle.
