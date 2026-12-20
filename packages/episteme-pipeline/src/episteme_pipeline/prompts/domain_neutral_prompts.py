"""Canonical frozen domain-neutral prompt templates for zero-tuning transfer.

Provides the ``prompts_domain_neutral`` prompt profile free of philosophy-of-science
personas and hardcoded German epistemic taxonomy instructions (e.g., Schurz
``Synthetisch``/``Analytisch`` or ``Essentieller Allsatz``). All ontology labels
and argumentative rubrics are injected strictly from the active ``SchemaConfig``.
"""

from __future__ import annotations

DOMAIN_NEUTRAL_PROFILE_NAME = "prompts_domain_neutral"
DOMAIN_NEUTRAL_PROFILE_VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# Phase 2 — NER and Local Relation Extraction
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_NER_DIRECT_PROMPT = """\
You are a precise structured information extraction assistant.
Extract all entities and their local relations from the following text chunk
strictly adhering to the provided schema.

{global_structural_anchor}

{working_memory_context}

### Entity Types (use exactly these labels)
{entity_types}

### Relation Types (use exactly these labels)
{relation_types}

### Instructions
1. Identify every mention that matches one of the allowed entity types.
2. Extract local relations between identified entities using only the allowed relation types.
3. Resolve pronouns or aliases using the local text and the active memory context.
4. Output strictly valid JSON matching the schema below. No text outside the JSON.

### Output Schema
{{
  "entities": [{{"id": "<str>", "label": "<entity_type>", "name": "<canonical name>", "text": "<span>"}}],
  "triples":  [{{"subject_id": "<str>", "predicate": "<relation_type>", "object_id": "<str>", "confidence": <float 0-1>}}],
  "working_memory": {{"state_delta": {{"active_entities": ["<str>"], "unresolved_references": ["<str>"], "current_argument_branch": "<str>"}}, "boundary_detected": false, "transitional_summary": null}}
}}

### Input Text
{chunk_text}
"""

DOMAIN_NEUTRAL_NER_REASONING_PROMPT = """\
You are a precise structured information extraction assistant.
Analyze the following text chunk and identify all entities and local relations
matching the provided schema.

{global_structural_anchor}

{working_memory_context}

### Entity Types
{entity_types}

### Relation Types
{relation_types}

### Instructions
1. Scan the text for candidate entity spans and map each to an allowed entity type.
2. Identify local relations between entity spans using only the allowed relation types.
3. Resolve pronouns or aliases using the active memory context.
Provide concise step-by-step analysis. Do NOT output JSON.

### Input Text
{chunk_text}
"""

DOMAIN_NEUTRAL_NER_FORMAT_PROMPT = """\
Convert the provided extraction analysis into strict JSON matching the output schema.

### Entity Types
{entity_types}

### Relation Types
{relation_types}

### Reasoning Output
{reasoning_text}

### Instructions
Output strictly valid JSON matching the schema below based on the analysis provided. No text outside the JSON.

### Output Schema
{{
  "entities": [{{"id": "<str>", "label": "<entity_type>", "name": "<canonical name>", "text": "<span>"}}],
  "triples":  [{{"subject_id": "<str>", "predicate": "<relation_type>", "object_id": "<str>", "confidence": <float 0-1>}}],
  "working_memory": {{"state_delta": {{"active_entities": ["<str>"], "unresolved_references": ["<str>"], "current_argument_branch": "<str>"}}, "boundary_detected": false, "transitional_summary": null}}
}}
"""

DOMAIN_NEUTRAL_NER_GLEANING_PROMPT = """\
You previously extracted entities from the following text:
--------
{chunk_text}
--------
These were already extracted:
{prior_extractions}

### Entity Types (use exactly these labels)
{entity_types}

### Relation Types (use exactly these labels)
{relation_types}

Are there any OTHER entities or local relations matching the allowed types above that were not extracted? Extract them using the exact same schema. If none, return empty lists.
"""

# ---------------------------------------------------------------------------
# Phase 2 — Entity Linking
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_ENTITY_LINKING_PROMPT = """\
You are resolving whether two entity mentions refer to the same entity.

### Mention A
Text: {mention_a_text}
Context chunk: {mention_a_context}

### Candidate B (from existing graph)
Name: {candidate_name}
Description: {candidate_description}
Related nodes: {candidate_neighborhood}

### Question
Do Mention A and Candidate B refer to the exact same entity?
Answer strictly: {{"same_entity": true/false, "confidence": <float 0-1>, "reasoning": "<one sentence>"}}
"""

# ---------------------------------------------------------------------------
# Phase 3 — Global Relation Extraction
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_GLOBAL_RELATION_DIRECT_PROMPT = """\
You are a precise relation extraction assistant.
Given two entities and their surrounding graph context, determine whether a
relation from the provided schema holds between them across document sections.

### Entity A
ID: {entity_a_id}
Name: {entity_a_name}
Type: {entity_a_type}
Local context: {entity_a_context}

### Entity B
ID: {entity_b_id}
Name: {entity_b_name}
Type: {entity_b_type}
Local context: {entity_b_context}

### Relation Types (use exactly these labels)
{relation_types}

### Subgraph Envelope
{subgraph_envelope}

### Instructions
Determine whether one of the allowed relation types holds between Entity A and Entity B.
If no allowed relation holds, set "relation" to null.
Output strictly valid JSON:
{{
  "relation": "<relation_type or null>",
  "confidence": <float 0-1>,
  "direction": "A_to_B or B_to_A",
  "reasoning": "<one sentence>"
}}
"""

DOMAIN_NEUTRAL_GLOBAL_RELATION_REASONING_PROMPT = """\
You are a precise relation extraction assistant.
Analyze whether one of the allowed relations holds between two entities across document sections.

### Entity A
ID: {entity_a_id}
Name: {entity_a_name}
Type: {entity_a_type}
Local context: {entity_a_context}

### Entity B
ID: {entity_b_id}
Name: {entity_b_name}
Type: {entity_b_type}
Local context: {entity_b_context}

### Relation Types
{relation_types}

### Subgraph Envelope
{subgraph_envelope}

### Instructions
1. Compare the descriptions and local contexts of Entity A and Entity B.
2. Inspect the subgraph envelope for supporting evidence connecting them.
3. Determine whether one of the allowed relation types holds and its direction (A_to_B or B_to_A).
Provide concise step-by-step analysis. Do NOT output JSON.
"""

DOMAIN_NEUTRAL_GLOBAL_RELATION_FORMAT_PROMPT = """\
Convert the provided relation analysis into strict JSON.

### Relation Types
{relation_types}

### Reasoning Output
{reasoning_text}

### Instructions
Based on the analysis provided, determine the relation between Entity A and Entity B.
If no allowed relation holds, set "relation" to null.
Output strictly valid JSON:
{{
  "relation": "<relation_type or null>",
  "confidence": <float 0-1>,
  "direction": "A_to_B or B_to_A",
  "reasoning": "<one sentence summarizing the input>"
}}
"""

DOMAIN_NEUTRAL_PAIR_GATING_DECISION_PROMPT = (
    """Is there a direct semantic relationship between {entity_a} and {entity_b}?"""
)

# ---------------------------------------------------------------------------
# Phase 4 — ADU Segmentation
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_ADU_SEGMENTATION_PROMPT = """\
You are a precise discourse segmentation assistant.
Identify all target discourse/argument units (ADUs) in the following text.

### Instructions
1. Distinguish substantive claim/evidence spans from non-substantive shell text.
2. Wrap each unit in markup tags: <AC1>text</AC1>, <AC2>text</AC2>, etc.
3. Return the full text with markup tags inserted without altering the original wording.
4. Also return the ordered list of identified AC IDs.

### Output Schema
{{
  "tagged_text": "<full text with <ACn>...</ACn> markup>",
  "adu_ids": ["AC1", "AC2", ...]
}}

### Input Text
{chunk_text}
"""

# ---------------------------------------------------------------------------
# Phase 4 — Argument Component Classification (ACC)
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_ACC_DIRECT_PROMPT = """\
You are a precise argument structure extraction assistant.
Given the following text with pre-identified Argumentative Discourse Units (ADUs),
classify each ADU and identify all relations between them strictly using the provided schema.

### Available Entities
{chunk_entities}

### Component Types (use exactly these labels)
{component_types}

### Relation Types (use exactly these labels)
{argument_relation_types}

### Instructions
1. For each <ACn> tag, assign exactly one component type from Component Types.
2. Identify all local relations between ADUs using only Relation Types (including optional conjunctive `premise_ids` when multiple premises act jointly, and optional `id` / `undercuts_relation_id` when a relation targets another relation).
3. Determine which of the available entities are explicitly mentioned or discussed in each ADU.
4. Classify each component's `intensional_mode` ("asserted" = endorsed by the author, "attributed" = attributed to another speaker or source, "suppositional" = conditional/counterfactual premise, "historical" = background context) and set `attributed_to` when attributed.
5. Output strictly valid JSON. No text outside the JSON.
6. Validate: the number of classified components must equal the number of input AC tags.

### Output Schema
{{
  "components": [{{"id": "<ACn>", "component_type": "<type>", "text": "<original span>", "plausibility": <float 0-1>, "entity_ids": ["<entity_id>"], "intensional_mode": "<asserted|attributed|suppositional|historical>", "attributed_to": "<agent_name_or_null>"}}],
  "relations":  [{{"id": "<optional_relation_id>", "source_id": "<ACn>", "premise_ids": ["<ACn>", "..."], "relation": "<relation_type>", "target_id": "<ACm>", "undercuts_relation_id": "<optional_target_relation_id>", "confidence": <float 0-1>, "weight": <float 0-1>}}]
}}

### Input Text (with ADU markup)
{tagged_text}
"""

DOMAIN_NEUTRAL_ACC_REASONING_PROMPT = """\
You are a precise argument structure extraction assistant.
Analyze the following text with pre-identified Argumentative Discourse Units (ADUs)
and reason about their component types and relations using only the provided schema.

### Available Entities
{chunk_entities}

### Component Types
{component_types}

### Relation Types
{argument_relation_types}

### Instructions
1. For each <ACn> tag, determine the best matching component type from Component Types.
2. Identify which available entities are mentioned or discussed in each ADU.
3. Analyze local relations between ADUs using only Relation Types, noting conjunctive premises (`premise_ids`) or relation-targeting edges (`undercuts_relation_id`).
4. Identify each component's `intensional_mode` ("asserted", "attributed", "suppositional", or "historical") and `attributed_to` speaker when attributed.
5. Ensure every AC tag is analyzed.
Provide concise step-by-step analysis. Do NOT output JSON.

### Input Text (with ADU markup)
{tagged_text}
"""

DOMAIN_NEUTRAL_ACC_FORMAT_PROMPT = """\
Convert the provided argument structure analysis into strict JSON.

### Component Types
{component_types}

### Relation Types
{argument_relation_types}

### Reasoning Output
{reasoning_text}

### Instructions
1. Output strictly valid JSON. No text outside the JSON.
2. Validate: the number of classified components must equal the number of input AC tags analyzed in the reasoning.

### Output Schema
{{
  "components": [{{"id": "<ACn>", "component_type": "<type>", "text": "<original span>", "plausibility": <float 0-1>, "entity_ids": ["<entity_id>"], "intensional_mode": "<asserted|attributed|suppositional|historical>", "attributed_to": "<agent_name_or_null>"}}],
  "relations":  [{{"id": "<optional_relation_id>", "source_id": "<ACn>", "premise_ids": ["<ACn>", "..."], "relation": "<relation_type>", "target_id": "<ACm>", "undercuts_relation_id": "<optional_target_relation_id>", "confidence": <float 0-1>, "weight": <float 0-1>}}]
}}
"""

# ---------------------------------------------------------------------------
# Phase 4 — ARC: Global Argument Relation Classification
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_ARC_DIRECT_PROMPT = """\
You are a precise argument relation classification assistant.
Given two argument components from different parts of a document, determine
whether one of the allowed relation types holds between them using the provided context.

### Component A
ID: {component_a_id}
Type: {component_a_type}
Text: {component_a_text}

### Component B
ID: {component_b_id}
Type: {component_b_type}
Text: {component_b_text}

### Relation Types (use exactly these labels)
{argument_relation_types}

### Graph Context (subgraph envelope)
{subgraph_envelope}

### Instructions
Determine whether Component A and Component B are connected by one of the allowed relation types.
If no allowed relation holds, set "relation_type" to null.
Output strictly valid JSON:
{{
  "relation_type": "<relation_type or null>",
  "confidence": <float 0-1>,
  "weight": <float 0-1>,
  "direction": "A_to_B or B_to_A",
  "reasoning": "<one sentence>"
}}
"""

DOMAIN_NEUTRAL_ARC_REASONING_PROMPT = """\
You are a precise argument relation classification assistant.
Analyze whether two argument components from different parts of a document are connected
by one of the allowed relation types.

### Component A
ID: {component_a_id}
Type: {component_a_type}
Text: {component_a_text}

### Component B
ID: {component_b_id}
Type: {component_b_type}
Text: {component_b_text}

### Relation Types
{argument_relation_types}

### Graph Context (subgraph envelope)
{subgraph_envelope}

### Instructions
1. Compare Component A and Component B against the allowed relation types.
2. Inspect the surrounding graph context for additional evidence.
3. Determine whether a relation holds and its direction (A_to_B or B_to_A).
Provide concise step-by-step analysis. Do NOT output JSON.
"""

DOMAIN_NEUTRAL_ARC_FORMAT_PROMPT = """\
Convert the provided argument relation analysis into strict JSON.

### Relation Types
{argument_relation_types}

### Reasoning Output
{reasoning_text}

### Instructions
Based on the analysis provided, determine whether the components are related or not (null).
Output strictly valid JSON:
{{
  "relation_type": "<relation_type or null>",
  "confidence": <float 0-1>,
  "weight": <float 0-1>,
  "direction": "A_to_B or B_to_A",
  "reasoning": "<one sentence summarizing the reasoning>"
}}
"""

# ---------------------------------------------------------------------------
# Phase 4 — Entity Maturation
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_ENTITY_SYNTHESIS_PROMPT = """\
Synthesize a single concise, factual canonical description for the following entity
based strictly on its representative context mentions.

### Entity Name
{entity_name}

### Representative Contexts (Top-k Envelopes)
{envelopes}

### Instructions
1. Read all provided representative contexts carefully.
2. Synthesize a concise, neutral canonical description grounded in the contexts.
3. Output strictly valid JSON. No text outside the JSON.

### Output Schema
{{
  "description": "<synthesized description>"
}}
"""

# ---------------------------------------------------------------------------
# Decision Engine Questions & Rubrics (Schema-Scoped / Domain-Neutral)
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_DECISION_RELEVANCE_QUESTION = """\
Does this text chunk contain substantive domain content relevant to the target extraction task, as opposed to formatting artifacts, table of contents, bibliography, or administrative boilerplate?
"""

DOMAIN_NEUTRAL_DECISION_RELEVANCE_CRITERIA = {
    "relevant": (
        "Substantive prose containing factual statements, entities, relations, "
        "claims, or evidence relevant to the active schema."
    ),
    "non_relevant": (
        "Formatting noise, bibliographic references, table of contents, index entries, "
        "copyright notices, or administrative boilerplate."
    ),
}

DOMAIN_NEUTRAL_DECISION_ACC_QUESTION = """\
Which component type from the active schema best describes the following text unit?
"""

DOMAIN_NEUTRAL_DECISION_ARC_QUESTION = """\
Which relation type from the active schema holds from the source component to the target component?
"""

DOMAIN_NEUTRAL_DECISION_GLEANING_QUESTION = """\
Does the source text contain salient entities or relations matching the active schema that are missing from the current extraction list?
"""

DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_QUESTION = """\
What is the equivalence relationship between the following two entities?
"""

DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_CRITERIA = {
    "IDENTICAL_MERGE": (
        "The two mentions refer to the exact same entity and should be merged into a single node."
    ),
    "HIERARCHICAL_SUBSUMPTION": (
        "One entity is a subtype or component of the other and must remain distinct."
    ),
    "DISTINCT_SEPARATE": (
        "The two mentions refer to distinct, independent entities and must not be merged."
    ),
}

DOMAIN_NEUTRAL_DECISION_CANONICAL_ELECTION_QUESTION = """\
Which of the following candidate entity names is the standard canonical designation?
"""

DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_QUESTION = """\
Determine whether the structured items from different document contexts represent the same entity or claim for graph fusion:
"""

DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_CRITERIA = {
    "EQUIVALENT_FUSION": (
        "The items express the same underlying entity or proposition across documents and should be fused."
    ),
    "COMPETING_THEORIES": (
        "The items represent competing or mutually incompatible claims and must remain separate."
    ),
    "DISTINCT_APPLICATIONS": (
        "The items represent distinct contexts or referents and must not be collapsed into one cluster."
    ),
}

# ---------------------------------------------------------------------------
# Refinement Prompts (Domain-Neutral)
# ---------------------------------------------------------------------------

DOMAIN_NEUTRAL_CONCEPT_SPLIT_PROMPT = """\
A hub entity appears to conflate two or more distinct senses or referents across contexts.
Partition ONLY the provided contexts of this entity into distinct senses.

### Target Entity
ID: {entity_id}
Name: {entity_name}
Type: {entity_label}
Description: {entity_description}

### Deficit Context
Theory ID: {theory_id}
Theory Lens: {theory_lens}
Rationale: {rationale}

### Conflicting Argument Atoms
{entity_atoms}

### Entity Source Chunks
{source_chunks}

### Instructions
1. Identify at least 2 distinct senses present in the provided chunks: {allowed_chunk_ids}.
2. Assign each sense a concise ``perspective`` label, a ``description``, and the exact subset of
   ``chunk_ids`` from [{allowed_chunk_ids}] that belong to that sense.
3. Do not invent chunk IDs outside [{allowed_chunk_ids}].
4. Output strictly valid JSON matching the schema.
"""

DOMAIN_NEUTRAL_PREMISE_RECOVERY_PROMPT = """\
An argument component lacks explicit supporting premises or a bridging link.
Re-read ONLY the provided source chunk(s) and recover any implicit premises supported by the text.

### Context
Theory ID: {theory_id}
Theory Lens: {theory_lens}
Deficit Rationale: {rationale}

### Target Ungrounded Claim(s)
{target_claims}

### Existing Argument Components in Target Chunks
{existing_atoms}

### Scoped Entities
{chunk_entities}

### Allowed Component Types
{component_types}

### Allowed Argument Relation Types
{argument_relation_types}

### Source Chunk Text(s)
{source_chunks}

### Instructions
1. Identify implicit premises or bridging assumptions supported by the source chunk(s).
2. Ground each recovered premise in its exact ``source_chunk_id`` from [{target_chunk_ids}].
3. Specify ``target_atom_id`` and ``relation_type`` from Allowed Argument Relation Types,
   plus optional scoping fields (``intensional_mode`` and ``attributed_to``) when relevant.
4. Do not duplicate components already listed in Existing Argument Components.
5. Output strictly valid JSON matching the schema.
"""

DOMAIN_NEUTRAL_AXIOM_GROUNDING_PROMPT = """\
A target statement lacks sufficient supporting empirical observations or quantitative evidence.
Inspect ONLY the provided source chunks to extract missed grounded observations and entities.

### Context
Theory ID: {theory_id}
Required Dimensions: {required_dimensions}
Parameter Names: {parameter_names}
Context Details: {theory_lens}
Deficit Rationale: {rationale}

### Target Statements
{target_atoms}

### Allowed Component Types
{component_types}

### Observation Component Types
{observation_component_types}

### Allowed Argument Relation Types
{argument_relation_types}

### Scoped Source Chunks
{source_chunks}

### Instructions
1. Extract concrete observation statements matching [{observation_component_types}]
   from the provided chunks: [{allowed_chunk_ids}].
2. Attach explicit ``measurements`` (``dimension``, ``value``, optional ``unit``) where present.
3. Ground each observation in its exact ``source_chunk_id`` from [{allowed_chunk_ids}] and link
   it to the target atom via ``target_atom_id`` and ``relation_type`` from Allowed Argument Relation Types.
4. Optionally extract any missed domain entities within those chunks.
5. Output strictly valid JSON matching the schema.
"""

DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_QUESTION = """\
Does the target entity exhibit genuinely distinct senses or referents across these passages, or do the passages refer to the same univocal entity?
"""

DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_CRITERIA = {
    "TRUE_POLYSEMY_SPLIT": (
        "The entity name denotes two or more distinct senses or referents across passages and must be split."
    ),
    "UNIVOCAL_DISAGREEMENT": (
        "The entity denotes a single shared referent about which passages make differing claims; keep it unified."
    ),
    "INSUFFICIENT_EVIDENCE": (
        "The provided passages do not establish clear semantic divergence; keep the entity unified."
    ),
}

DOMAIN_NEUTRAL_DECISION_ENTHYMEME_RECOVERABILITY_QUESTION = """\
Does the provided source context contain an implicit premise or bridging assumption that supports or challenges the target claim?
"""

DOMAIN_NEUTRAL_DECISION_OBSERVATION_GROUNDING_QUESTION = """\
Does the provided source passage contain a factual observation, measurement, or finding relevant to grounding the target statement?
"""

__all__ = [
    "DOMAIN_NEUTRAL_ACC_DIRECT_PROMPT",
    "DOMAIN_NEUTRAL_ACC_FORMAT_PROMPT",
    "DOMAIN_NEUTRAL_ACC_REASONING_PROMPT",
    "DOMAIN_NEUTRAL_ADU_SEGMENTATION_PROMPT",
    "DOMAIN_NEUTRAL_ARC_DIRECT_PROMPT",
    "DOMAIN_NEUTRAL_ARC_FORMAT_PROMPT",
    "DOMAIN_NEUTRAL_ARC_REASONING_PROMPT",
    "DOMAIN_NEUTRAL_AXIOM_GROUNDING_PROMPT",
    "DOMAIN_NEUTRAL_CONCEPT_SPLIT_PROMPT",
    "DOMAIN_NEUTRAL_DECISION_ACC_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_ARC_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_CRITERIA",
    "DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_CANONICAL_ELECTION_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_ENTHYMEME_RECOVERABILITY_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_GLEANING_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_OBSERVATION_GROUNDING_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_CRITERIA",
    "DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_RELEVANCE_CRITERIA",
    "DOMAIN_NEUTRAL_DECISION_RELEVANCE_QUESTION",
    "DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_CRITERIA",
    "DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_QUESTION",
    "DOMAIN_NEUTRAL_ENTITY_LINKING_PROMPT",
    "DOMAIN_NEUTRAL_ENTITY_SYNTHESIS_PROMPT",
    "DOMAIN_NEUTRAL_GLOBAL_RELATION_DIRECT_PROMPT",
    "DOMAIN_NEUTRAL_GLOBAL_RELATION_FORMAT_PROMPT",
    "DOMAIN_NEUTRAL_GLOBAL_RELATION_REASONING_PROMPT",
    "DOMAIN_NEUTRAL_NER_DIRECT_PROMPT",
    "DOMAIN_NEUTRAL_NER_FORMAT_PROMPT",
    "DOMAIN_NEUTRAL_NER_GLEANING_PROMPT",
    "DOMAIN_NEUTRAL_NER_REASONING_PROMPT",
    "DOMAIN_NEUTRAL_PAIR_GATING_DECISION_PROMPT",
    "DOMAIN_NEUTRAL_PREMISE_RECOVERY_PROMPT",
    "DOMAIN_NEUTRAL_PROFILE_NAME",
    "DOMAIN_NEUTRAL_PROFILE_VERSION",
]
