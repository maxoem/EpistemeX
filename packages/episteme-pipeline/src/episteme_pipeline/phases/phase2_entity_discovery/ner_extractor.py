"""
LLMNERExtractor — Named Entity Recognition and local relation extraction.

Uses LlamaIndex's astructured_predict to call the LLM with a typed Pydantic
output schema. The NER prompt (from pipeline/prompts/default_prompts.py) is
injected with {entity_types} and {relation_types} from SchemaConfig at runtime.

On LLM or structured-decoding failure the extractor lets the exception propagate
so ``Phase2Runner``'s ``CheckpointedStreamExecutor`` leaves the chunk unprocessed
for retry and triggers ``SystematicChunkFailure`` if an entire initial batch fails
systematically. Chunks that legitimately contain no entities return empty lists
and are checkpointed normally.

CoT strategy (from docs/workflow/2_entity_discovery/prompting.md):
  The prompt instructs the model to first identify logical connectives and
  argument structure before classifying, which improves relation extraction
  accuracy for dense philosophical prose.
"""

from __future__ import annotations

import logging
import string
from enum import Enum
from typing import Any

from episteme_contracts.domain import L2Entity, L2Triple, TextAnchor
from episteme_contracts.fingerprint import Fingerprintable
from episteme_contracts.protocols.decision import DecisionEngine, GleaningStoppingOracle
from episteme_contracts.schema import SchemaConfig

from episteme_pipeline.config import StructuredPromptBundle
from episteme_pipeline.decision.gleaning import FixedPassGleaningOracle
from episteme_pipeline.llm import ensure_structured_llm
from episteme_pipeline.phases.phase2_entity_discovery.mention_context_injector import (
    DefaultMentionContextInjector,
    MentionContextInjector,
)
from episteme_pipeline.phases.phase2_entity_discovery.models import NERExtractionOutput
from episteme_pipeline.prompts import (
    NER_DIRECT_PROMPT,
    NER_FORMAT_PROMPT,
    NER_GLEANING_PROMPT,
    NER_REASONING_PROMPT,
)
from episteme_pipeline.protocols.extraction_strategies import NERExtractor
from episteme_pipeline.protocols.prompts import PromptContextual
from episteme_pipeline.utils.identifiers import stable_entity_id as _stable_entity_id

logger = logging.getLogger(__name__)


def _format_type_definitions(type_names: list[str], definitions: dict[str, str]) -> str:
    """Format schema type names alongside optional definitions as bullet lines.

    Parameters
    ----------
    type_names : list of str
        Ordered ontology labels declared in the active ``SchemaConfig``.
    definitions : dict of str to str
        Mapping from ontology label to human-readable definition text.

    Returns
    -------
    str
        Newline-delimited bullet list of type names and definitions.
    """
    lines: list[str] = []
    for name in type_names:
        definition = definitions.get(name, "").strip()
        if definition:
            lines.append(f"- {name}: {definition}")
        else:
            lines.append(f"- {name}")
    return "\n".join(lines)


def _template_field_names(template: str) -> set[str]:
    """Extract format placeholder field names from a Python format template string.

    Parameters
    ----------
    template : str
        Prompt template string using ``{field}`` placeholders.

    Returns
    -------
    set of str
        Set of top-level placeholder field names referenced by ``template``.
    """
    formatter = string.Formatter()
    fields: set[str] = set()
    try:
        for _, field_name, _, _ in formatter.parse(template):
            if field_name:
                fields.add(field_name.split(".", 1)[0].split("[", 1)[0])
    except ValueError:
        return set()
    return fields


DEFAULT_NER_PROMPTS = StructuredPromptBundle(
    direct_template=NER_DIRECT_PROMPT,
    reasoning_template=NER_REASONING_PROMPT,
    format_template=NER_FORMAT_PROMPT,
    gleaning_template=NER_GLEANING_PROMPT,
)


class LLMNERExtractor(NERExtractor):
    """Default NERExtractor using LlamaIndex LLM structured prediction.

    Accepts any LlamaIndex BaseLLM (LiteLLM, OpenAI, Ollama, etc.).

    Parameters
    ----------
    llm : Any
        Underlying LLM instance.
    prompts : StructuredPromptBundle or None, default None
        Prompt bundle for direct, reasoning, format, and gleaning templates.
    max_gleanings : int, default 0
        Maximum extraction iterations if no dynamic stopping oracle is supplied.
    mention_context_injector : Any, default None
        Textual context injector for mentions.
    strategy : Any, default "direct_constrained"
        Decoding strategy.
    stopping_oracle : GleaningStoppingOracle or None, default None
        Stopping oracle evaluating whether additional passes are warranted.
    """

    def __init__(
        self,
        llm: Any,
        prompts: StructuredPromptBundle | None = None,
        max_gleanings: int = 0,
        mention_context_injector: Any = None,
        strategy: Any = "direct_constrained",
        stopping_oracle: GleaningStoppingOracle | None = None,
    ) -> None:
        self.llm = ensure_structured_llm(llm)
        self.max_gleanings = max_gleanings
        self.mention_context_injector: MentionContextInjector = (
            mention_context_injector or DefaultMentionContextInjector()
        )
        self.prompts = prompts or DEFAULT_NER_PROMPTS
        self.strategy = strategy
        self.stopping_oracle = stopping_oracle or FixedPassGleaningOracle(
            max_passes=max_gleanings
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic NER extractor configuration.

        Returns
        -------
        dict of str to Any
            Dictionary containing class identifier, max gleanings, strategy,
            and fingerprints of stopping oracle and language model.
        """
        from episteme_pipeline.runs.fingerprints import fingerprint_method

        oracle_fp = (
            self.stopping_oracle.fingerprint()
            if isinstance(self.stopping_oracle, Fingerprintable)
            else fingerprint_method(self.stopping_oracle)
        )
        strategy_str = (
            self.strategy.value
            if isinstance(self.strategy, Enum)
            else str(self.strategy)
        )
        return {
            "class": self.__class__.__name__,
            "max_gleanings": self.max_gleanings,
            "strategy": strategy_str,
            "llm": fingerprint_method(self.llm),
            "stopping_oracle": oracle_fp,
        }

    @classmethod
    def from_config(
        cls,
        llm: Any,
        config: Any,
        decision_engine: DecisionEngine | None = None,
        mention_context_injector: Any = None,
    ) -> LLMNERExtractor:
        """Construct LLMNERExtractor with dependencies wired from Phase2Config.

        Parameters
        ----------
        llm : Any
            LlamaIndex BaseLLM instance.
        config : Phase2Config
            Phase 2 configuration.
        decision_engine : DecisionEngine or None, default None
            Optional decision engine for stopping oracle.
        mention_context_injector : Any, default None
            Optional custom mention context injector.

        Returns
        -------
        LLMNERExtractor
            Configured extractor instance.
        """
        from episteme_pipeline.decision.gleaning import JevGleaningGate

        stopping_oracle = JevGleaningGate.create(
            decision_engine=decision_engine,
            config=config.gleaning,
            prompts=config.ner_prompts,
        )

        return cls(
            llm=llm,
            prompts=config.ner_prompts,
            max_gleanings=config.gleaning.max_passes,
            mention_context_injector=mention_context_injector,
            strategy=config.ner_decoding_strategy,
            stopping_oracle=stopping_oracle,
        )

    async def extract(
        self,
        chunk_id: str,
        chunk_text: str,
        schema: SchemaConfig,
        memory: Any | None = None,
        anchor: Any | None = None,
        *,
        chunk_text_anchor: TextAnchor | None = None,
        source_doc_id: str | None = None,
    ) -> tuple[list[L2Entity], list[L2Triple], dict | None, bool, str | None]:
        """Extract entities, local triples, and working-memory updates from a chunk.

        Parameters
        ----------
        chunk_id : str
            Identifier of the source chunk.
        chunk_text : str
            Plain text content of the chunk.
        schema : SchemaConfig
            Active ontology schema constraining entity and relation labels.
        memory : Any or None, optional
            Optional episodic working-memory context for sequential extraction.
        anchor : Any or None, optional
            Optional global structural anchor providing document context.
        chunk_text_anchor : TextAnchor or None, optional
            Document-relative span anchor for ``chunk_text`` used to offset
            mention bounds to document coordinates.
        source_doc_id : str or None, optional
            Source document identifier fallback when ``chunk_text_anchor`` omits it.

        Returns
        -------
        tuple of (list of L2Entity, list of L2Triple, dict or None, bool, str or None)
            Extracted entities with attached ``TextAnchor`` bounds, local triples,
            working-memory delta, semantic-boundary flag, and transitional summary.
        """
        global_structural_anchor_str = (
            anchor.to_prompt_context() if isinstance(anchor, PromptContextual) else ""
        )
        working_memory_str = (
            memory.to_prompt_context() if isinstance(memory, PromptContextual) else ""
        )

        all_raw_entities = []
        all_raw_triples = []
        memory_update: dict | None = None
        boundary_detected = False
        transitional_summary: str | None = None

        entity_types_str = schema.node_types_str()
        relation_types_str = schema.relation_types_str()

        primary_kwargs: dict[str, Any] = {
            "global_structural_anchor": global_structural_anchor_str,
            "working_memory_context": working_memory_str,
            "entity_types": entity_types_str,
            "relation_types": relation_types_str,
            "chunk_text": chunk_text,
        }
        primary_templates: list[str] = []
        if isinstance(self.prompts, StructuredPromptBundle):
            primary_templates.extend(
                tpl
                for tpl in (
                    self.prompts.direct_template,
                    self.prompts.reasoning_template,
                    self.prompts.format_template,
                )
                if tpl
            )
        elif isinstance(self.prompts, str) and self.prompts:
            primary_templates.append(self.prompts)
        primary_fields: set[str] = set()
        for tpl in primary_templates:
            primary_fields.update(_template_field_names(tpl))
        if "entity_type_definitions" in primary_fields:
            primary_kwargs["entity_type_definitions"] = _format_type_definitions(
                schema.node_types, schema.node_definitions
            )
        if "relation_type_definitions" in primary_fields:
            primary_kwargs["relation_type_definitions"] = _format_type_definitions(
                schema.relation_types, schema.relation_definitions
            )

        raw: NERExtractionOutput = await self.llm.predict_structured(
            NERExtractionOutput,
            self.prompts,
            strategy=self.strategy,
            **primary_kwargs,
        )
        raw = raw.validate_references()
        all_raw_entities.extend(raw.entities)
        all_raw_triples.extend(raw.triples)
        if raw.working_memory:
            memory_update = raw.working_memory.state_delta
            boundary_detected = raw.working_memory.boundary_detected
            transitional_summary = raw.working_memory.transitional_summary

        # Unified gleanings loop via stopping oracle
        gleaning_prompt = (
            self.prompts.gleaning_template
            if isinstance(self.prompts, StructuredPromptBundle)
            else None
        ) or NER_GLEANING_PROMPT
        pass_count = 0
        while True:
            should_continue, _ = await self.stopping_oracle.should_glean(
                chunk_text=chunk_text,
                current_extractions=all_raw_entities,
                pass_count=pass_count,
            )
            if not should_continue:
                break
            pass_count += 1
            prior_text = ", ".join([e.name for e in all_raw_entities])
            gleaning_kwargs: dict[str, Any] = {
                "chunk_text": chunk_text,
                "prior_extractions": prior_text,
                "entity_types": entity_types_str,
                "relation_types": relation_types_str,
            }
            if isinstance(gleaning_prompt, str):
                gleaning_fields = _template_field_names(gleaning_prompt)
                if "entity_type_definitions" in gleaning_fields:
                    gleaning_kwargs["entity_type_definitions"] = (
                        _format_type_definitions(
                            schema.node_types, schema.node_definitions
                        )
                    )
                if "relation_type_definitions" in gleaning_fields:
                    gleaning_kwargs["relation_type_definitions"] = (
                        _format_type_definitions(
                            schema.relation_types, schema.relation_definitions
                        )
                    )
            raw_glean: NERExtractionOutput = await self.llm.predict_structured(
                NERExtractionOutput,
                gleaning_prompt,
                **gleaning_kwargs,
            )
            raw_glean = raw_glean.validate_references()
            if not raw_glean.entities and not raw_glean.triples:
                break  # model found nothing new

            all_raw_entities.extend(raw_glean.entities)
            all_raw_triples.extend(raw_glean.triples)

        # Validate labels against schema (drop unknown types silently)
        valid_node_types = set(schema.node_types)
        valid_rel_types = set(schema.relation_types)

        valid_entities = [e for e in all_raw_entities if e.label in valid_node_types]
        if len(valid_entities) < len(all_raw_entities):
            logger.debug(
                "Dropped %d entities with unknown labels for chunk %s",
                len(all_raw_entities) - len(valid_entities),
                chunk_id,
            )

        # local_id -> stable graph ID
        id_map: dict[str, str] = {}
        entities: list[L2Entity] = []
        base_offset = (
            chunk_text_anchor.char_start
            if chunk_text_anchor is not None
            and chunk_text_anchor.char_start is not None
            else 0
        )
        resolved_doc_id = (
            chunk_text_anchor.source_doc_id
            if chunk_text_anchor is not None and chunk_text_anchor.source_doc_id
            else source_doc_id
        )
        used_spans: set[tuple[int, int]] = set()

        for ext in valid_entities:
            stable_id = _stable_entity_id(ext.label, ext.name)
            id_map[ext.id] = stable_id

            # Topologically inject the textual envelope bounds and recover character offsets
            span_result = self.mention_context_injector.resolve_and_inject(
                chunk_text=chunk_text,
                mention_name=ext.name,
                mention_quote=ext.mention_quote,
                chunk_id=chunk_id,
                used_spans=used_spans,
            )
            if span_result is not None:
                used_spans.add((span_result.char_start, span_result.char_end))
                textual_envelope = span_result.envelope
                entity_anchor: TextAnchor | None = TextAnchor(
                    source_doc_id=resolved_doc_id,
                    char_start=base_offset + span_result.char_start,
                    char_end=base_offset + span_result.char_end,
                    verbatim_quote=span_result.matched_quote,
                )
            else:
                textual_envelope = None
                entity_anchor = None

            entities.append(
                L2Entity(
                    id=stable_id,
                    label=ext.label,
                    name=ext.name,
                    description=ext.mention_quote
                    if ext.mention_quote != ext.name
                    else None,
                    textual_envelope=textual_envelope,
                    confidence=ext.confidence,
                    text_anchor=entity_anchor,
                    source_chunk_ids=[chunk_id],
                )
            )

        triples: list[L2Triple] = []
        for t in all_raw_triples:
            if t.predicate not in valid_rel_types:
                continue
            subj_id = id_map.get(t.subject_id)
            obj_id = id_map.get(t.object_id)
            if subj_id is None or obj_id is None:
                continue
            triples.append(
                L2Triple(
                    subject_id=subj_id,
                    predicate=t.predicate,
                    object_id=obj_id,
                    confidence=t.confidence,
                    scope="local",
                    source_chunk_id=chunk_id,
                )
            )

        return entities, triples, memory_update, boundary_detected, transitional_summary
