"""
LLMACCClassifier — default ACCClassifier implementation.

Classifies each pre-tagged ADU as ANTECEDENT / EMPIRICAL_OBSERVATION and identifies
local SUPPORTS / ATTACKS / Z1_CORRELATION relations between them in a single LLM pass.

Stable component IDs are generated as:
  ac_{sha256(chunk_id + ":" + ac_tag_id)[:14]}

This ensures idempotent MERGE writes: re-processing the same chunk produces
the same IDs, so Neo4j deduplicates automatically.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any

from episteme_contracts.domain import L2Entity, TextAnchor, TheoryAtom, TheoryRelation
from episteme_contracts.schema import SchemaConfig

from episteme_pipeline.llm import ensure_structured_llm
from episteme_pipeline.phases.phase4_argument_mining.adu_segmenter import (
    recover_adu_text_anchors,
    strip_adu_markup,
)
from episteme_pipeline.phases.phase4_argument_mining.models import (
    ACCOutput,
    DomainNeutralACCOutput,
    ExtractedComponent,
)
from episteme_pipeline.phases.phase4_argument_mining.pairing import stable_component_id
from episteme_pipeline.protocols.argument_mining import ACCClassifier

logger = logging.getLogger(__name__)

_stable_component_id = stable_component_id


class LLMACCClassifier(ACCClassifier):
    """
    Default ACCClassifier using LlamaIndex LLM structured prediction.
    Accepts any LlamaIndex BaseLLM.
    """

    def __init__(
        self,
        llm,
        prompts: Any = None,
        strategy: Any = "direct_constrained",
        *,
        include_schurz_epistemic_fields: bool = False,
    ) -> None:
        self.llm = ensure_structured_llm(llm)
        self.prompts = prompts
        self.strategy = strategy
        self.include_schurz_epistemic_fields = include_schurz_epistemic_fields

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic ACC classifier configuration.

        Returns
        -------
        dict of str to Any
            Dictionary containing strategy, Schurz metadata flag, and LLM
            fingerprint.
        """
        from episteme_pipeline.runs.fingerprints import fingerprint_method

        strategy_str = (
            self.strategy.value
            if isinstance(self.strategy, Enum)
            else str(self.strategy)
        )
        return {
            "class": self.__class__.__name__,
            "strategy": strategy_str,
            "include_schurz_epistemic_fields": self.include_schurz_epistemic_fields,
            "llm": fingerprint_method(self.llm),
        }

    async def classify(
        self,
        chunk_id: str,
        tagged_text: str,
        adu_ids: list[str],
        schema: SchemaConfig,
        chunk_entities: list[L2Entity] | None = None,
        *,
        adu_anchors: dict[str, TextAnchor] | None = None,
    ) -> tuple[list[TheoryAtom], list[TheoryRelation]]:
        """Classify segmented ADUs and extract intra-chunk argument relations.

        Parameters
        ----------
        chunk_id : str
            Identifier of the source chunk.
        tagged_text : str
            Chunk text annotated with ``<ACn>...</ACn>`` ADU markup.
        adu_ids : list of str
            Ordered ADU identifiers present in ``tagged_text``.
        schema : SchemaConfig
            Active ontology schema constraining component and relation labels.
        chunk_entities : list of L2Entity or None, optional
            Entities previously extracted from ``chunk_id`` for mention binding.
        adu_anchors : dict of str to TextAnchor or None, optional
            Pre-recovered document-relative ``TextAnchor`` bounds keyed by ADU ID.

        Returns
        -------
        tuple of (list of TheoryAtom, list of TheoryRelation)
            Classified theory atoms with ``TextAnchor`` bounds and local relations.
        """
        chunk_entities_str = (
            "\n".join([f"- {e.id}: {e.name} ({e.label})" for e in chunk_entities])
            if chunk_entities
            else "None"
        )
        output_cls: type[ACCOutput | DomainNeutralACCOutput] = (
            ACCOutput
            if self.include_schurz_epistemic_fields
            else DomainNeutralACCOutput
        )
        raw: ACCOutput | DomainNeutralACCOutput = await self.llm.predict_structured(
            output_cls,
            self.prompts,
            strategy=self.strategy,
            component_types=", ".join(schema.component_types),
            argument_relation_types=", ".join(schema.argument_relation_types),
            tagged_text=tagged_text,
            chunk_entities=chunk_entities_str,
        )

        raw = raw.validate_references()

        # Map LLM-local AC tags to stable graph IDs
        effective_anchors = (
            adu_anchors
            if adu_anchors is not None
            else recover_adu_text_anchors(
                strip_adu_markup(tagged_text), tagged_text, adu_ids
            )
        )
        id_map: dict[str, str] = {}
        components: list[TheoryAtom] = []

        for ext in raw.components:
            if ext.component_type not in schema.component_types:
                logger.warning(
                    "Dropped unknown component type %r in chunk %s",
                    ext.component_type,
                    chunk_id,
                )
                continue
            stable_id = _stable_component_id(chunk_id, ext.id)
            id_map[ext.id] = stable_id
            prior_val = ext.plausibility
            components.append(
                TheoryAtom(
                    id=stable_id,
                    text=ext.text,
                    component_type=ext.component_type,
                    source_chunk_id=chunk_id,
                    confidence=ext.confidence,
                    **({"modal_prior": prior_val} if prior_val is not None else {}),
                    entity_ids=ext.entity_ids,
                    epistemic_status=(
                        ext.epistemic_status
                        if isinstance(ext, ExtractedComponent)
                        else None
                    ),
                    scope_type=(
                        ext.scope_type if isinstance(ext, ExtractedComponent) else None
                    ),
                    intensional_mode=ext.intensional_mode,
                    attributed_to=ext.attributed_to,
                    text_anchor=effective_anchors.get(ext.id),
                )
            )

        valid_arg_rel_types = set(schema.argument_relation_types)
        pending: list[Any] = [
            r for r in raw.relations if r.relation in valid_arg_rel_types
        ]
        for r in raw.relations:
            if r.relation not in valid_arg_rel_types:
                logger.warning(
                    "Dropped unknown argument relation type %r in chunk %s",
                    r.relation,
                    chunk_id,
                )

        # Fixed-point resolution so local relation references (undercuts_relation_id / target_id)
        # resolve deterministically regardless of relation order in ACCOutput.relations.
        relations: list[TheoryRelation] = []
        local_rel_id_map: dict[str, str] = {}
        while pending:
            progressed = False
            next_pending: list[Any] = []
            for r in pending:
                raw_premises = (
                    r.premise_ids
                    if r.premise_ids
                    else ([r.source_id] if r.source_id else [])
                )
                mapped_premises: list[str] = []
                missing_premise = False
                for pid in raw_premises:
                    mapped_pid = id_map.get(pid)
                    if mapped_pid is None:
                        missing_premise = True
                        break
                    mapped_premises.append(mapped_pid)
                if missing_premise or not mapped_premises:
                    continue

                source_id = mapped_premises[0]
                premise_tuple = (
                    tuple(mapped_premises)
                    if len(mapped_premises) > 1 or r.premise_ids
                    else ()
                )

                undercuts_rel_id: str | None = None
                if r.undercuts_relation_id is not None:
                    if r.undercuts_relation_id in local_rel_id_map:
                        undercuts_rel_id = local_rel_id_map[r.undercuts_relation_id]
                    else:
                        next_pending.append(r)
                        continue

                if r.target_id in id_map:
                    target_id = id_map[r.target_id]
                elif r.target_id in local_rel_id_map:
                    target_id = local_rel_id_map[r.target_id]
                elif undercuts_rel_id is not None and not r.target_id:
                    target_id = undercuts_rel_id
                else:
                    # Wait in case r.target_id references a local relation ID not yet resolved
                    if any(other.id == r.target_id for other in pending):
                        next_pending.append(r)
                        continue
                    continue

                rel = TheoryRelation(
                    source_id=source_id,
                    target_id=target_id,
                    premise_ids=premise_tuple,
                    undercuts_relation_id=undercuts_rel_id,
                    relation_type=r.relation,
                    confidence=r.confidence,
                    scope="local",
                    weight=r.weight if r.weight is not None else r.confidence,
                )
                relations.append(rel)
                if r.id:
                    local_rel_id_map[r.id] = rel.relation_id
                progressed = True

            if not progressed:
                break
            pending = next_pending

        return components, relations
