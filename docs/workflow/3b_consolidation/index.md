# Phase 3b: Latent Graph Consolidation

## Overview

Phase 3b performs a fast mathematical sweep over the Text-Attributed Graph (TAG) to resolve parallel entity collisions
(aliases/duplicates) created during parallel document ingestion. Unlike generative fusion passes, Phase 3b is a purely
mathematical, non-generative step that does not make LLM calls.

## Purpose

By executing prior to argument mining, Phase 3b consolidates duplicate Layer 2 (L2) entities into single canonical
nodes. This reduces redundancy in the graph and ensures that downstream phases (Phase 4: Entity Maturation, Phase 4b:
Argument Mining, and Phase 5: Alignment & Theory Fusion) operate on clean, deduplicated entity identities.

## Theoretical Foundation

See [Epistemic Grounding & Dense Alignment](../../concepts/dense_alignment.md)
and [ADR 0003](../../adr/0003-coreference-absorbed-into-fusion.md):

- **Latent Topological Invariance**: Using high-dimensional dense vector embeddings to assert that entity aliases map to
  the same conceptual latent coordinate.
- **Structural Relation Overlap**: Verifying topological similarity via Jaccard overlap of each entity's 1-hop relation
  neighborhood.
- **Conformal Borderline Verification**: Pairs in the borderline similarity band are gated through `BorderlinePairVerifier` using Mondrian split conformal prediction sets (`task_id="p3b_merge"`). See [Conformal Prediction & Calibrated Decision Routing](../../architecture/conformal_prediction.md).

## Components & Workflow

The consolidation process follows a deterministic flow:

```mermaid
flowchart TD
    A[Get L2 Entities from Graph] --> B[Embed Textual Envelopes]
    B --> C[Compute Pairwise Cosine Similarity Matrix]
    C --> D[Identify Candidate Pairs >= dense_similarity_threshold]
    D --> E[Retrieve 1-Hop Phase 3 Relations]
    E --> F[Calculate Jaccard Similarity of Relation Signatures]
    F --> G{Overlap >= relation_overlap_threshold<br>& same label?}
    G -->|Yes| H[Add Candidate Merge Edge]
    G -->|No| I[Discard Candidate Pair]
    H --> J[Compute Clique-Constrained Clusters<br>min_internal_similarity & max_diameter]
    J --> K[Elect Canonical Entity based on source_chunk_ids count]
    K --> L[Generate Canonicalization Artifacts]
```

### 1. Vector Similarity Verification

For each Layer 2 entity in the graph, we embed its `textual_envelope` (falling back to `name` if missing) using the
project's embedding model. We compute a pairwise cosine similarity matrix. Only candidate pairs of the same entity label
that meet or exceed the configured `dense_similarity_threshold` are considered.

### 2. Topological Relation Overlap Verification

To prevent false-positive vector merges (e.g. matching two different philosophers mentioned in identical contexts), we
perform a topological check. For each candidate pair, we retrieve their 1-hop Phase 3 relations from the graph. We then
compute the Jaccard similarity index of their relation signatures:

$$J (A, B) = \frac{|Rel (A) \cap Rel (B)|}{|Rel (A) \cup Rel (B)|}$$

Where a relation signature is defined by direction, predicate (relation type), and the ID of the neighboring entity:

- Outgoing: `OUT:predicate:object_id`
- Incoming: `IN:predicate:subject_id`

If the Jaccard similarity is equal to or greater than `relation_overlap_threshold`, the entities are queued for merging.

### 3. Clustering and Canonicalization

Using **Clique-Constrained Complete-Linkage Clustering** ([`clique_constrained_components`](../../reference/graph-api.md)),
we partition candidate pairs into clusters while strictly enforcing the pairwise internal similarity floor
(`min_internal_similarity`) and maximum diameter bound (`max_diameter`). This mathematically prevents single-linkage bridge
chaining ($A \sim B \sim C$ where $A \not\sim C$) from collapsing distinct philosophical concepts through polysemous bridges.
For each cluster:

- We elect a **canonical entity** based on grounding (the entity associated with the largest number of
  `source_chunk_ids`) or via calibrated System 1 categorical election when `decision_engine` is available.
- We generate a map from all other duplicate entity IDs in the cluster to the elected canonical entity ID.
- We emit `Canonicalization` artifacts detailing the resolution mapping.

## Implementation Details

- **Runner**: `Phase3bLatentConsolidationRunner` in `pipeline/phases/phase3b_consolidation/__init__.py`
- **Consolidation Sweep Logic**: `LatentGraphConsolidation` in `pipeline/phases/phase3b_consolidation/consolidation.py`
- **Configuration Class**: `Phase3bConfig` in `pipeline/config.py`

## Configuration

The following parameters are configured under `Phase3bConfig` in `pipeline/config.py`:

| Parameter                         | Type                                | Default   | Description                                                        |
|:----------------------------------|:------------------------------------|:----------|:-------------------------------------------------------------------|
| `enabled`                         | `bool`                              | `True`    | Whether to execute the latent consolidation sweep.                 |
| `dense_similarity_threshold`      | `float`                             | `0.85`    | Minimum cosine similarity between entity textual envelopes.        |
| `relation_overlap_threshold`      | `float`                             | `0.8`     | Minimum Jaccard similarity of 1-hop relation signatures.           |
| `use_csls`                        | `bool`                              | `True`    | Cross-Domain Similarity Local Scaling to correct hub anisotropy.   |
| `csls_k_nearest`                  | `int`                               | `10`      | Neighborhood size for CSLS mean similarity calculation.            |
| `min_internal_similarity`         | `float`                             | `0.70`    | Pairwise similarity floor preventing non-transitive bridge merges. |
| `max_diameter`                    | `float \| None`                     | `None`    | Optional maximum cluster diameter constraint.                      |
| `verification`                    | `ConsolidationVerificationConfig`   | `default` | Encapsulated verification sub-config for calibrated merge checks.  |
| `verification.enabled`            | `bool`                              | `False`   | Enables System 1 Jev Choice verification for borderline pairs.     |
| `verification.similarity_lower`   | `float`                             | `0.75`    | Lower cosine similarity bound for borderline verification band.    |
| `verification.similarity_upper`   | `float`                             | `0.88`    | Upper cosine similarity bound for borderline verification band.    |
| `verification.confidence_threshold` | `float`                           | `0.80`    | Empirical accuracy threshold required to confirm borderline merge. |
| `verification.conformal_alpha`    | `float`                             | `0.05`    | Significance level defining error budget ($1 - \alpha \ge 95\%$ coverage). |
| `verification.borderline_merge_prompts` | `StructuredPromptBundle \| None` | `default` | Versioned prompt bundle defining question, rubric, and context format. |
| `verification.canonical_election_prompts` | `StructuredPromptBundle \| None` | `default` | Versioned prompt bundle for canonical academic surface form election. |

### Borderline Cluster Verification & Conformal Calibration (ISSUE-045, ISSUE-046)

When `verification.enabled` is active with an injected `DecisionEngine`:

1. **Borderline Band Guard ($0.75 \le \text{cosine} \le 0.88$)**: Candidate entity pairs in this ambiguous band are evaluated via Jev `Choice` over `["IDENTICAL_MERGE", "HIERARCHICAL_SUBSUMPTION", "DISTINCT_SEPARATE"]`.
2. **Distribution-Free Conformal Prediction Sets**: Rather than relying on fragile scalar probability thresholds (which suffer from softmax miscalibration and distributional shift), the decision engine computes a conformal prediction set $C(X) \subseteq \mathcal{Y}$ satisfying finite-sample coverage guarantees:
   $$P(Y \in C(X)) \ge 1 - \alpha$$
   For $\alpha = 0.05$, the true ontological relationship is guaranteed to be contained in $C(X)$ with at least 95% probability.
3. **Automated Triage Routing**:
   - **Singleton Set ($|C(X)| = 1$)**: High epistemic confidence. If $C(X) = \{\text{IDENTICAL\_MERGE}\}$, the merge is approved immediately in sub-10ms with zero LLM token consumption. If $C(X) = \{\text{DISTINCT\_SEPARATE}\}$ or $\{\text{HIERARCHICAL\_SUBSUMPTION}\}$, the entities are safely preserved as distinct nodes.
   - **Multi-Class Set ($|C(X)| > 1$)**: Epistemic ambiguity (e.g., $C(X) = \{\text{IDENTICAL\_MERGE}, \text{HIERARCHICAL\_SUBSUMPTION}\}$). Merging is strictly aborted to prevent catastrophic ontological conflation.
   - **Empty Set ($|C(X)| = \emptyset$)**: Out-of-distribution anomaly. Merging is aborted.
4. **Canonical Surface Form Election**: Rather than solely relying on mention counts, Jev `Choice` elects the standard scholarly academic terminology from candidate entities using the versioned `decision_canonical_election` prompt bundle.
5. **Prompt Governance**: Decision questions, rubrics, and the context formatting string (`Name: {name}\nType: {type}\nEnvelope: {envelope}\n1-Hop Relational Neighborhood: {relations}`) are encapsulated in `StructuredPromptBundle` and managed centrally via `PromptProvider` (with remote versioning and Langfuse tracking).

## Phase Contract

**Inputs:**

- Layer 2 entities and Layer 3 relation edges from the `graph_store`.
- Textual envelopes/names of entities.

**Outputs:**

- `Canonicalization` artifacts indicating which original entity maps to which canonical entity.

**Invariants:**

- Entities with different labels (e.g., `Concept` vs. `Person`) are never merged.
- If both entities have no relations, the Jaccard overlap evaluates to `0.0` (two isolated nodes are not automatically
  merged).
- Borderline pairs require singleton conformal approval when Jev cluster verification is active.

## Related Sections

- **Concepts**: [Epistemic Grounding & Dense Alignment](../../concepts/dense_alignment.md)
- **Previous Phase**: [Phase 3: Global Relation Extraction](../3_relation_extraction/)
- **Next Phase**: [Phase 4: Entity Maturation](../4_entity_maturation/)
- **Reference**: [Configuration Reference](../../reference/config.md)
