# [ISSUE-175] `GraphValidator` Domain Semantics, Epistemic Scoping (`IntensionalMode`), and Open-World KG Misunderstandings

| Metadata | Details |
| :--- | :--- |
| **Issue ID** | `ISSUE-175` |
| **Domain / Category** | `21-Studio Workflow & Shell Redesign` — Epistemic Domain Logic & TheoryNet Semantics |
| **Target Package(s)** | `packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py`, `packages/episteme-contracts/src/episteme_contracts/schema.py` |
| **Priority** | **High** *(False-positive logical contradictions across intensional scopes, broken default `inverse_symmetry` axiom on open-world KGs, and L2/L3 layer conflation)* |
| **Status** | `Resolved` |
| **Introduced In** | Commit `f7edc6b` (`feat(studio): redesign ontology contextual inspector and TBox workspace (ISSUE-171)`) |
| **Related Issues** | [ISSUE-170](archive/ISSUE-170-declarative-ontology-validation-and-store-agnostic-graph-validator.md), [ISSUE-172](ISSUE-172-default-schema-tbox-inconsistency-and-validation-gaps.md), [ISSUE-174](ISSUE-174-graph-validator-hexagonal-boundaries-cypher-injection-and-unwired-lifecycle.md) |

---

## 1. Problem Statement

The six ABox rules implemented in [`GraphValidator.validate_state`](../../packages/episteme-pipeline/src/episteme_pipeline/graph/validation.py#L231-L472) and enabled in [`DEFAULT_VALIDATION_POLICIES`](../../packages/episteme-contracts/src/episteme_contracts/schema.py#L415-L452) exhibit four significant domain misunderstandings of Episteme's three-layer `TheoryNet` architecture:

1. **Epistemic scope blindness — ignores `IntensionalMode` (ADR-0023):**
   - `direct_disjointness` and `transitive_disjointness` (`validation.py:280-335`) evaluate support vs. attack paths solely over `(source_id, target_id)` without checking `TheoryAtom.intensional_mode` (`asserted`, `attributed`, `suppositional`, `historical`).
   - In scientific and philosophical literature, an author frequently cites an opponent's *attributed* argument attacking a thesis (`intensional_mode="attributed"`) or introduces a *suppositional* premise in a *reductio ad absurdum* (`intensional_mode="suppositional"`). Flagging cross-scope support/attack pairs as logical contradictions reintroduces the exact epistemic scope pollution ADR-0023 was designed to prevent.
2. **Open-World vs. Closed-World misunderstanding in `inverse_symmetry` (`validation.py:373-415`, `schema.py:440-445`):**
   - `inverse_symmetry` is `enabled=True` by default in `DEFAULT_VALIDATION_POLICIES` and treats any symmetric relation (`RELATED_TO`, `CONTRADICTS`, `COHERES_WITH`) or inverse-mapped relation (`PART_OF -> HAS_PART`) without an explicitly materialized reverse edge `(target, rel, source)` as a graph violation.
   - However, `episteme-pipeline` never materializes reciprocal symmetric or inverse edges during extraction or projection. Under open-world scientific literature extraction, symmetry and inverse mappings are **inference/query-expansion axioms**, not ABox completeness errors; enabling this rule by default flags almost every valid `RELATED_TO`, `CONTRADICTS`, `COHERES_WITH`, or `PART_OF` edge as broken.
3. **L2 / L3 layer conflation and flat node-ID collision (`validation.py:143-229`, `267-335`):**
   - `_extract_graph_records` collapses L2 `L2Entity` nodes and L3 `TheoryAtom` nodes into a single `nodes: dict[str, _NodeRecord]` map, silently overwriting an entry if an ID overlaps, and combines L2 `L2Triple` edges (`item_type="relation"`) with L3 `TheoryRelation` edges (`item_type="arg_relation"`) into the same `pair_edges` and `pos_adj` structures.
   - Consequently, `direct_disjointness` and `transitive_disjointness` traverse mixed L2 entity triples and L3 argumentative hypergraph edges as if they belonged to a single inference plane.
4. **Additional semantic and rule-evaluation bugs:**
   - **`type_constraints` ignores L2 labels and relation types (`validation.py:338-352`):** Only checks `node.is_l3 and node.node_type not in valid_component_types`; invalid L2 `entity.label`s and undeclared L2/L3 `relation_type`s pass unchecked.
   - **Case-sensitivity mismatch (`validation.py:259-264` vs. `schema.py:594-650`):** `validate_state` uses exact-case `set` membership for `pos_relations`, `neg_relations`, and `domain_range_constraints`, while `SchemaConfig` helpers normalize via `.upper()` — causing `GraphValidator` and `SchemaConfig` to disagree on mixed-case extracted predicates.
   - **Duplicate violations (`validation.py:284-312`):** If a relation pair has opposite polarities *and* appears in `schema.disjoint_relations`, `direct_disjointness` emits two violations for the same edge pair.
   - **Incomplete `functional_cardinality` reporting (`validation.py:355-370`):** Emits a single violation referencing only `sorted_targets[1]` as `target_id` instead of identifying the conflicting functional edge set cleanly.

---

## 2. Target Changes & Deliverables

1. **Make `direct_disjointness` and `transitive_disjointness` `IntensionalMode`-aware:**
   - Carry `intensional_mode` (defaulting to `"asserted"`) on L3 node records, and restrict dialectical contradiction checks (`direct_disjointness`, `transitive_disjointness`) to asserted authorial commitments (or intra-scope comparisons), never conflating `attributed`/`suppositional`/`historical` nodes with `asserted` nodes.
2. **Fix `inverse_symmetry` semantics (`schema.py` & `validation.py`):**
   - Disable `inverse_symmetry` by default in `DEFAULT_VALIDATION_POLICIES` (opt-in closed-world completeness check, or move materialization/canonicalization to projection/query time rather than treating missing materialized reverse edges as ABox errors).
3. **Separate L2 and L3 validation namespaces:**
   - Keep L2 entity/triple maps separate from L3 atom/relation maps (`(layer, node_id)` keying) so node IDs cannot collide and `transitive_disjointness` / `direct_disjointness` operate strictly within their respective layer semantics.
4. **Harden rule coverage and normalization:**
   - Extend `type_constraints` to also validate L2 `node_type` against `schema.node_types` and edge `relation_type` against declared `relation_types` / `argument_relation_types` (or `predicate_aliases`).
   - Normalize predicate lookups consistently with `SchemaConfig` and deduplicate overlapping polarity/`disjoint_relations` violations.

---

## 3. Acceptance Criteria

- [x] Asserted support + attributed/suppositional attack on the same target no longer triggers false `direct_disjointness` / `transitive_disjointness` violations.
- [x] `DEFAULT_VALIDATION_POLICIES` does not emit spurious `inverse_symmetry` violations on standard unidirectional `RELATED_TO` / `CONTRADICTS` / `COHERES_WITH` / `PART_OF` edges in extracted runs.
- [x] L2 and L3 node/edge spaces are validated without cross-layer ID collisions or mixed L2+L3 transitive paths.
- [x] `type_constraints` validates L2 `node_types` and declared `relation_types` / `argument_relation_types`, and case normalization matches `SchemaConfig`.
