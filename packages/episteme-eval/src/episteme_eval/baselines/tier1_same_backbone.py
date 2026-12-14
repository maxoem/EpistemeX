"""Tier-1 controlled same-backbone LLM and dense-chunk RAG baselines.

All Tier-1 baselines accept the exact same ``ModelPorts`` (or
:class:`EvalModelPorts`) as the full 8-stage pipeline, implement
:class:`~episteme_contracts.fingerprint.Fingerprintable`, record full
:class:`~episteme_contracts.runs.RunUsageSummary` /
:class:`~episteme_contracts.evaluation.CostLatencyProfile` telemetry, report
``empty_prediction_rate`` and ``schema_parse_failure_rate``, and contain zero
benchmark-specific regexes or hardcoded gold IDs.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol, runtime_checkable

import numpy as np
from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.models import EmbeddingModel, StructuredLLM
from episteme_contracts.runs import RunUsageSummary
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from pydantic import BaseModel, Field, ValidationError

from episteme_eval.baselines.base import (
    BaselineExecutionResult,
    ModelPortsLike,
    PromptBundleLike,
    build_baseline_snapshot,
    capture_baseline_usage,
    fingerprint_collaborator,
    resolve_prompt_bundle,
)
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.retrievers.adapters import DenseChunkContextRetriever
from episteme_eval.retrievers.budget import TokenBudgeter

SINGLE_PASS_EXTRACTION_PROMPT = (
    "Extract a structured knowledge and argumentation graph from the passage.\n"
    "Allowed entity node types: {node_types}\n"
    "Allowed entity relation predicates: {relation_types}\n"
    "Allowed argument component types: {component_types}\n"
    "Allowed argument relation types: {argument_relation_types}\n"
    "Passage:\n{passage}\n"
)

FLAT_OPENIE_CHUNK_PROMPT = (
    "Extract entities and local relational triples from the single passage chunk.\n"
    "Allowed entity node types: {node_types}\n"
    "Allowed relation predicates: {relation_types}\n"
    "Chunk:\n{passage}\n"
)


class SinglePassEntityItem(BaseModel):
    """Structured entity item emitted by single-pass LLM extraction."""

    id: str
    name: str
    label: str = "Concept"
    description: str | None = None


class SinglePassTripleItem(BaseModel):
    """Structured L2 triple item emitted by single-pass LLM extraction."""

    subject_id: str
    predicate: str
    object_id: str
    confidence: float = 0.85


class SinglePassAtomItem(BaseModel):
    """Structured L3 theory atom item emitted by single-pass LLM extraction."""

    id: str
    text: str
    component_type: str = "ObservationUnit"
    confidence: float = 0.85
    entity_ids: list[str] = Field(default_factory=list)


class SinglePassRelationItem(BaseModel):
    """Structured L3 theory relation item emitted by single-pass LLM extraction."""

    id: str | None = None
    source_id: str
    target_id: str
    relation_type: str
    confidence: float = 0.85


class SinglePassExtractionOutput(BaseModel):
    """Single-pass structured LLM output capturing L2 and L3 predictions."""

    entities: list[SinglePassEntityItem] = Field(default_factory=list)
    triples: list[SinglePassTripleItem] = Field(default_factory=list)
    atoms: list[SinglePassAtomItem] = Field(default_factory=list)
    relations: list[SinglePassRelationItem] = Field(default_factory=list)


class FlatChunkOpenIEOutput(BaseModel):
    """Per-chunk structured OpenIE output without cross-chunk linking or CSLS."""

    entities: list[SinglePassEntityItem] = Field(default_factory=list)
    triples: list[SinglePassTripleItem] = Field(default_factory=list)


def _group_chunks_by_document(
    chunks: Sequence[L1Chunk],
) -> list[tuple[str, list[L1Chunk]]]:
    """Group chunks deterministically by ``source_doc_id`` preserving order."""
    grouped: dict[str, list[L1Chunk]] = {}
    for chunk in chunks:
        doc_key = chunk.source_doc_id or chunk.id
        grouped.setdefault(doc_key, []).append(chunk)
    return list(grouped.items())


@runtime_checkable
class _NamedModel(Protocol):
    """Structural protocol for LLM adapters exposing a ``model_name`` attribute."""

    model_name: str


def _resolve_llm_model_name(llm: StructuredLLM) -> str:
    """Resolve model name via explicit protocol or ``Fingerprintable`` metadata."""
    if (
        isinstance(llm, _NamedModel)
        and isinstance(llm.model_name, str)
        and llm.model_name
    ):
        return llm.model_name
    if isinstance(llm, Fingerprintable):
        fp = llm.fingerprint()
        if isinstance(fp, Mapping):
            direct = fp.get("model_name")
            if isinstance(direct, str) and direct:
                return direct
            nested = fp.get("base_llm")
            if isinstance(nested, Mapping):
                nested_name = nested.get("model_name")
                if isinstance(nested_name, str) and nested_name:
                    return nested_name
    return type(llm).__name__


def _format_fallback_prompt(template: str, **prompt_args: Any) -> str:
    """Render ``template`` for fallback token estimation without failing on custom keys."""
    try:
        return template.format(**prompt_args)
    except (KeyError, IndexError, ValueError, TypeError):
        return template


class SinglePassStructuredLLMBaseline:
    """Tier-1 same-backbone single-pass ``StructuredLLM`` baseline.

    Prompts the **exact same ``StructuredLLM``** from ``ModelPorts`` to extract
    a ``TheoryNet`` (or ``KnowledgeGraph``) in one structured call per document
    without multi-stage linking, CSLS global retrieval, clique consolidation,
    conformal cascades, or D-QBAF projection—isolating the exact architectural
    lift of Episteme's 8-stage pipeline.

    Parameters
    ----------
    models : ModelPortsLike
        Port bundle carrying the shared ``StructuredLLM`` (and optional
        ``EmbeddingModel``).
    schema : SchemaConfig or None, optional
        Schema governing node, relation, and argument component vocabularies.
    target_mode : {"theory_net", "knowledge_graph"}, default "theory_net"
        Whether L3 atoms/relations are retained alongside L2 entities/triples.
    prompt_template : str or PromptBundleLike or None, optional
        Prompt template or ``StructuredPromptBundle`` interpolated per document.
    decoding_strategy : str, default "direct_constrained"
        Constrained decoding strategy forwarded to ``predict_structured``.
    model_pricing : Mapping of str to Mapping of str to float or None, optional
        Optional USD per-1M token pricing overrides.
    budgeter : TokenBudgeter or None, optional
        Shared ``tiktoken`` counter used for fallback usage accounting.
    name : str, default "single_pass_structured_llm"
        Baseline identifier.
    """

    def __init__(
        self,
        *,
        models: ModelPortsLike,
        schema: SchemaConfig | None = None,
        target_mode: Literal["theory_net", "knowledge_graph"] = "theory_net",
        prompt_template: str | PromptBundleLike | None = None,
        decoding_strategy: str = "direct_constrained",
        model_pricing: Mapping[str, Mapping[str, float]] | None = None,
        budgeter: TokenBudgeter | None = None,
        name: str = "single_pass_structured_llm",
    ) -> None:
        """Initialize the same-backbone single-pass structured LLM baseline."""
        if not isinstance(models.llm, StructuredLLM):
            raise TypeError(
                "SinglePassStructuredLLMBaseline requires models.llm to satisfy "
                "the StructuredLLM protocol."
            )
        self.llm: StructuredLLM = models.llm
        self.embedding_model: EmbeddingModel | None = (
            models.embedding_model
            if isinstance(models.embedding_model, EmbeddingModel)
            else None
        )
        self.schema = schema or DEFAULT_SCHEMA
        self.target_mode: Literal["theory_net", "knowledge_graph"] = target_mode
        (
            self._prompt_bundle,
            self._prompt_template,
            self._prompt_fp,
        ) = resolve_prompt_bundle(prompt_template, SINGLE_PASS_EXTRACTION_PROMPT)
        self.decoding_strategy = decoding_strategy
        self._model_pricing = (
            {k: dict(v) for k, v in model_pricing.items()} if model_pricing else None
        )
        self.budgeter = budgeter or TokenBudgeter()
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable baseline fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "target_mode": self.target_mode,
            "decoding_strategy": self.decoding_strategy,
            "prompt_fp": self._prompt_fp,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "llm": fingerprint_collaborator(self.llm),
            "embedding_model": fingerprint_collaborator(self.embedding_model),
        }

    async def run(
        self,
        chunks: Sequence[L1Chunk],
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Execute single-pass structured extraction across grouped document chunks."""
        t0 = time.perf_counter()
        fp = stable_fingerprint(self.fingerprint())
        resolved_run_id = run_id or f"tier1-singlepass-{fp[:8]}"
        groups = _group_chunks_by_document(chunks)

        entities: list[L2Entity] = []
        triples: list[L2Triple] = []
        atoms: list[TheoryAtom] = []
        relations: list[TheoryRelation] = []
        empty_units = 0
        parse_failure_units = 0

        with capture_baseline_usage(
            model_pricing=self._model_pricing, budgeter=self.budgeter
        ) as recorder:
            for doc_idx, (doc_key, doc_chunks) in enumerate(groups):
                passage = "\n\n".join(c.text for c in doc_chunks if c.text.strip())
                chunk_ids = [c.id for c in doc_chunks]
                first_chunk_id = chunk_ids[0] if chunk_ids else ""
                prompt_args: dict[str, Any] = {
                    "node_types": self.schema.node_types_str(),
                    "relation_types": self.schema.relation_types_str(),
                    "component_types": ", ".join(self.schema.component_types),
                    "argument_relation_types": ", ".join(
                        self.schema.argument_relation_types
                    ),
                    "passage": passage,
                }
                rendered_prompt = _format_fallback_prompt(
                    self._prompt_template, **prompt_args
                )
                events_before = recorder.observed_event_count
                try:
                    raw_out = await self.llm.predict_structured(
                        SinglePassExtractionOutput,
                        self._prompt_bundle,
                        strategy=self.decoding_strategy,
                        **prompt_args,
                    )
                    parsed = (
                        raw_out
                        if isinstance(raw_out, SinglePassExtractionOutput)
                        else SinglePassExtractionOutput.model_validate(raw_out)
                    )
                except (ValidationError, ValueError, TypeError, RuntimeError):
                    parse_failure_units += 1
                    empty_units += 1
                    if recorder.observed_event_count == events_before:
                        recorder.record_fallback_call(
                            prompt_text=rendered_prompt,
                            output_text="",
                            model_name=_resolve_llm_model_name(self.llm),
                        )
                    continue

                if recorder.observed_event_count == events_before:
                    recorder.record_fallback_call(
                        prompt_text=rendered_prompt,
                        output_text=parsed.model_dump_json(),
                        model_name=_resolve_llm_model_name(self.llm),
                    )

                unit_has_predictions = bool(
                    parsed.entities
                    or parsed.triples
                    or parsed.atoms
                    or parsed.relations
                )
                if not unit_has_predictions:
                    empty_units += 1

                prefix = f"sp_{doc_idx}_{doc_key}"
                entity_id_map: dict[str, str] = {}
                for e_idx, ent in enumerate(parsed.entities):
                    scoped_id = f"{prefix}::ent::{ent.id or e_idx}"
                    entity_id_map[ent.id] = scoped_id
                    entities.append(
                        L2Entity(
                            id=scoped_id,
                            label=ent.label,
                            name=ent.name,
                            description=ent.description,
                            source_chunk_ids=chunk_ids,
                        )
                    )

                for tr in parsed.triples:
                    subj_id = entity_id_map.get(
                        tr.subject_id, f"{prefix}::ent::{tr.subject_id}"
                    )
                    obj_id = entity_id_map.get(
                        tr.object_id, f"{prefix}::ent::{tr.object_id}"
                    )
                    triples.append(
                        L2Triple(
                            subject_id=subj_id,
                            predicate=tr.predicate,
                            object_id=obj_id,
                            confidence=float(tr.confidence),
                            scope="global",
                            source_chunk_id=first_chunk_id or None,
                        )
                    )

                if self.target_mode == "theory_net":
                    atom_id_map: dict[str, str] = {}
                    for a_idx, atom in enumerate(parsed.atoms):
                        scoped_atom_id = f"{prefix}::atom::{atom.id or a_idx}"
                        atom_id_map[atom.id] = scoped_atom_id
                        atoms.append(
                            TheoryAtom(
                                id=scoped_atom_id,
                                text=atom.text,
                                component_type=atom.component_type,
                                source_chunk_id=first_chunk_id,
                                confidence=float(atom.confidence),
                                entity_ids=[
                                    entity_id_map.get(eid, eid)
                                    for eid in atom.entity_ids
                                ],
                            )
                        )
                    for r_idx, rel in enumerate(parsed.relations):
                        src = atom_id_map.get(
                            rel.source_id, f"{prefix}::atom::{rel.source_id}"
                        )
                        tgt = atom_id_map.get(
                            rel.target_id, f"{prefix}::atom::{rel.target_id}"
                        )
                        relations.append(
                            TheoryRelation(
                                id=rel.id or f"{prefix}::rel::{r_idx}",
                                source_id=src,
                                target_id=tgt,
                                relation_type=rel.relation_type,
                                confidence=float(rel.confidence),
                                scope="global",
                            )
                        )

        elapsed = time.perf_counter() - t0
        total_units = len(groups)
        empty_rate = float(empty_units) / float(total_units) if total_units > 0 else 1.0
        parse_fail_rate = (
            float(parse_failure_units) / float(total_units) if total_units > 0 else 0.0
        )
        usage = recorder.build_usage_summary(
            stage_name=self.name, wall_clock_seconds=elapsed
        )
        snapshot, cost_profile = build_baseline_snapshot(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            schema=self.schema,
            documents=documents,
            chunks=chunks,
            entities=entities,
            global_triples=triples,
            theory_atoms=atoms,
            theory_relations=relations,
            usage_summary=usage,
            wall_clock_seconds=elapsed,
            embedding_model=self.embedding_model,
            authoritative=True,
        )
        return BaselineExecutionResult(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            tier="tier1_same_backbone",
            snapshot=snapshot,
            usage_summary=usage,
            cost_profile=cost_profile,
            empty_prediction_rate=empty_rate,
            schema_parse_failure_rate=parse_fail_rate,
            total_units=total_units,
            empty_units=empty_units,
            parse_failure_units=parse_failure_units,
        )


class FlatLLMOpenIEBaseline:
    """Tier-1 same-backbone per-chunk OpenIE baseline without CSLS or consolidation.

    Calls the injected ``StructuredLLM`` independently per ``L1Chunk`` and
    keeps extracted entity IDs strictly chunk-local, omitting Stage-3 CSLS
    global retrieval, Stage-4 clique consolidation, and Stage-5 maturation.

    Parameters
    ----------
    models : ModelPortsLike
        Port bundle carrying the shared ``StructuredLLM``.
    schema : SchemaConfig or None, optional
        Schema governing node and relation vocabularies.
    prompt_template : str or PromptBundleLike or None, optional
        Prompt template interpolated per chunk.
    decoding_strategy : str, default "direct_constrained"
        Constrained decoding strategy forwarded to ``predict_structured``.
    model_pricing : Mapping of str to Mapping of str to float or None, optional
        Optional USD per-1M token pricing overrides.
    budgeter : TokenBudgeter or None, optional
        Shared ``tiktoken`` counter used for fallback usage accounting.
    name : str, default "flat_llm_openie"
        Baseline identifier.
    """

    def __init__(
        self,
        *,
        models: ModelPortsLike,
        schema: SchemaConfig | None = None,
        prompt_template: str | PromptBundleLike | None = None,
        decoding_strategy: str = "direct_constrained",
        model_pricing: Mapping[str, Mapping[str, float]] | None = None,
        budgeter: TokenBudgeter | None = None,
        name: str = "flat_llm_openie",
    ) -> None:
        """Initialize the per-chunk flat LLM OpenIE baseline."""
        if not isinstance(models.llm, StructuredLLM):
            raise TypeError(
                "FlatLLMOpenIEBaseline requires models.llm to satisfy the "
                "StructuredLLM protocol."
            )
        self.llm: StructuredLLM = models.llm
        self.embedding_model: EmbeddingModel | None = (
            models.embedding_model
            if isinstance(models.embedding_model, EmbeddingModel)
            else None
        )
        self.schema = schema or DEFAULT_SCHEMA
        (
            self._prompt_bundle,
            self._prompt_template,
            self._prompt_fp,
        ) = resolve_prompt_bundle(prompt_template, FLAT_OPENIE_CHUNK_PROMPT)
        self.decoding_strategy = decoding_strategy
        self._model_pricing = (
            {k: dict(v) for k, v in model_pricing.items()} if model_pricing else None
        )
        self.budgeter = budgeter or TokenBudgeter()
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable baseline fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "decoding_strategy": self.decoding_strategy,
            "prompt_fp": self._prompt_fp,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "llm": fingerprint_collaborator(self.llm),
            "embedding_model": fingerprint_collaborator(self.embedding_model),
        }

    async def run(
        self,
        chunks: Sequence[L1Chunk],
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Extract chunk-local entities and triples independently per ``L1Chunk``."""
        t0 = time.perf_counter()
        fp = stable_fingerprint(self.fingerprint())
        resolved_run_id = run_id or f"tier1-openie-{fp[:8]}"

        entities: list[L2Entity] = []
        local_triples: list[L2Triple] = []
        empty_units = 0
        parse_failure_units = 0

        with capture_baseline_usage(
            model_pricing=self._model_pricing, budgeter=self.budgeter
        ) as recorder:
            for c_idx, chunk in enumerate(chunks):
                prompt_args: dict[str, Any] = {
                    "node_types": self.schema.node_types_str(),
                    "relation_types": self.schema.relation_types_str(),
                    "passage": chunk.text,
                }
                rendered_prompt = _format_fallback_prompt(
                    self._prompt_template, **prompt_args
                )
                events_before = recorder.observed_event_count
                try:
                    raw_out = await self.llm.predict_structured(
                        FlatChunkOpenIEOutput,
                        self._prompt_bundle,
                        strategy=self.decoding_strategy,
                        **prompt_args,
                    )
                    parsed = (
                        raw_out
                        if isinstance(raw_out, FlatChunkOpenIEOutput)
                        else FlatChunkOpenIEOutput.model_validate(raw_out)
                    )
                except (ValidationError, ValueError, TypeError, RuntimeError):
                    parse_failure_units += 1
                    empty_units += 1
                    if recorder.observed_event_count == events_before:
                        recorder.record_fallback_call(
                            prompt_text=rendered_prompt,
                            output_text="",
                            model_name=_resolve_llm_model_name(self.llm),
                        )
                    continue

                if recorder.observed_event_count == events_before:
                    recorder.record_fallback_call(
                        prompt_text=rendered_prompt,
                        output_text=parsed.model_dump_json(),
                        model_name=_resolve_llm_model_name(self.llm),
                    )

                if not parsed.entities and not parsed.triples:
                    empty_units += 1

                chunk_prefix = f"chunk_{c_idx}_{chunk.id}"
                id_map: dict[str, str] = {}
                for e_idx, ent in enumerate(parsed.entities):
                    scoped_id = f"{chunk_prefix}::e{e_idx}_{ent.id}"
                    id_map[ent.id] = scoped_id
                    entities.append(
                        L2Entity(
                            id=scoped_id,
                            label=ent.label,
                            name=ent.name,
                            description=ent.description,
                            source_chunk_ids=[chunk.id],
                        )
                    )
                for tr in parsed.triples:
                    local_triples.append(
                        L2Triple(
                            subject_id=id_map.get(
                                tr.subject_id, f"{chunk_prefix}::{tr.subject_id}"
                            ),
                            predicate=tr.predicate,
                            object_id=id_map.get(
                                tr.object_id, f"{chunk_prefix}::{tr.object_id}"
                            ),
                            confidence=float(tr.confidence),
                            scope="local",
                            source_chunk_id=chunk.id,
                        )
                    )

        elapsed = time.perf_counter() - t0
        total_units = len(chunks)
        empty_rate = float(empty_units) / float(total_units) if total_units > 0 else 1.0
        parse_fail_rate = (
            float(parse_failure_units) / float(total_units) if total_units > 0 else 0.0
        )
        usage = recorder.build_usage_summary(
            stage_name=self.name, wall_clock_seconds=elapsed
        )
        snapshot, cost_profile = build_baseline_snapshot(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            schema=self.schema,
            documents=documents,
            chunks=chunks,
            entities=entities,
            local_triples=local_triples,
            usage_summary=usage,
            wall_clock_seconds=elapsed,
            embedding_model=self.embedding_model,
            authoritative=True,
        )
        return BaselineExecutionResult(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            tier="tier1_same_backbone",
            snapshot=snapshot,
            usage_summary=usage,
            cost_profile=cost_profile,
            empty_prediction_rate=empty_rate,
            schema_parse_failure_rate=parse_fail_rate,
            total_units=total_units,
            empty_units=empty_units,
            parse_failure_units=parse_failure_units,
        )


class DenseChunkRAGBaseline:
    """Tier-1 same-backbone dense chunk RAG baseline without graph structure.

    Indexes raw ``L1Chunk`` text using the **exact same ``EmbeddingModel``**
    from ``ModelPorts`` (with zero metadata ``anchored_node_id`` expansion
    cheats) and integrates directly with :class:`DenseChunkContextRetriever` for
    token-budget parity in ``SubgraphRetrievalEvaluator`` and
    ``GraphQAReasoningEvaluator``.

    Parameters
    ----------
    models : ModelPortsLike
        Port bundle providing the shared ``EmbeddingModel``.
    schema : SchemaConfig or None, optional
        Optional active schema stored on the resulting ``RunSnapshot``.
    candidate_top_k : int, default 20
        Maximum chunk candidates requested before token-budget packing.
    budgeter : TokenBudgeter or None, optional
        Shared ``tiktoken`` counter and context packer.
    name : str, default "dense_chunk_rag"
        Baseline identifier.
    """

    def __init__(
        self,
        *,
        models: ModelPortsLike,
        schema: SchemaConfig | None = None,
        candidate_top_k: int = 20,
        budgeter: TokenBudgeter | None = None,
        name: str = "dense_chunk_rag",
    ) -> None:
        """Initialize the same-backbone dense chunk RAG baseline."""
        if models.embedding_model is None or not isinstance(
            models.embedding_model, EmbeddingModel
        ):
            raise ValueError(
                "DenseChunkRAGBaseline requires models.embedding_model to satisfy "
                "the EmbeddingModel protocol."
            )
        self.embedding_model: EmbeddingModel = models.embedding_model
        self.schema = schema or DEFAULT_SCHEMA
        self.candidate_top_k = max(1, int(candidate_top_k))
        self.budgeter = budgeter or TokenBudgeter()
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable baseline fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "candidate_top_k": self.candidate_top_k,
            "budgeter": self.budgeter.fingerprint(),
            "embedding_model": fingerprint_collaborator(self.embedding_model),
        }

    async def run(
        self,
        chunks: Sequence[L1Chunk],
        *,
        documents: Sequence[L1Document] = (),
        run_id: str | None = None,
    ) -> BaselineExecutionResult:
        """Embed raw chunks with the shared ``EmbeddingModel`` into a ``RunSnapshot``."""
        t0 = time.perf_counter()
        fp = stable_fingerprint(self.fingerprint())
        resolved_run_id = run_id or f"tier1-denserag-{fp[:8]}"

        nonempty_indices = [i for i, c in enumerate(chunks) if c.text.strip()]
        embedded_vectors: dict[int, list[float]] = {}
        embed_tokens = 0
        if nonempty_indices:
            texts = [chunks[i].text for i in nonempty_indices]
            embed_tokens = sum(self.budgeter.count_tokens(t) for t in texts)
            vectors = await self.embedding_model.aget_text_embedding_batch(texts)
            for idx, vec in zip(nonempty_indices, vectors, strict=True):
                embedded_vectors[idx] = [float(x) for x in vec]

        indexed_chunks: list[L1Chunk] = []
        empty_units = 0
        for idx, chunk in enumerate(chunks):
            vec = embedded_vectors.get(idx)
            if (
                vec is None
                or float(np.linalg.norm(np.asarray(vec, dtype=np.float32))) <= 1e-12
            ):
                empty_units += 1
            # Strip metadata anchor expansion cheats while preserving provenance fields.
            clean_meta = {
                k: v for k, v in chunk.metadata.items() if k != "anchored_node_id"
            }
            indexed_chunks.append(
                chunk.model_copy(
                    update={
                        "embedding": vec,
                        "metadata": clean_meta,
                    }
                )
            )

        elapsed = time.perf_counter() - t0
        total_units = len(chunks)
        empty_rate = float(empty_units) / float(total_units) if total_units > 0 else 1.0
        usage = RunUsageSummary(
            billed_prompt_tokens=embed_tokens,
            prompt_tokens=embed_tokens,
            stage_latencies_seconds={self.name: round(elapsed, 6)},
        )
        snapshot, cost_profile = build_baseline_snapshot(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            schema=self.schema,
            documents=documents,
            chunks=indexed_chunks,
            usage_summary=usage,
            wall_clock_seconds=elapsed,
            embedding_model=self.embedding_model,
            authoritative=True,
        )
        return BaselineExecutionResult(
            run_id=resolved_run_id,
            baseline_name=self.name,
            baseline_fingerprint=fp,
            tier="tier1_same_backbone",
            snapshot=snapshot,
            usage_summary=usage,
            cost_profile=cost_profile,
            empty_prediction_rate=empty_rate,
            schema_parse_failure_rate=0.0,
            total_units=total_units,
            empty_units=empty_units,
            parse_failure_units=0,
        )

    def as_context_retriever(self, snapshot: RunSnapshot) -> DenseChunkContextRetriever:
        """Return a :class:`DenseChunkContextRetriever` sharing this baseline's embedder."""
        return DenseChunkContextRetriever(
            grounding_view=snapshot.grounding,
            embedding_model=self.embedding_model,
            retrieval_view=snapshot.retrieval,
            candidate_top_k=self.candidate_top_k,
            budgeter=self.budgeter,
        )


__all__ = [
    "FLAT_OPENIE_CHUNK_PROMPT",
    "SINGLE_PASS_EXTRACTION_PROMPT",
    "DenseChunkRAGBaseline",
    "FlatChunkOpenIEOutput",
    "FlatLLMOpenIEBaseline",
    "SinglePassAtomItem",
    "SinglePassEntityItem",
    "SinglePassExtractionOutput",
    "SinglePassRelationItem",
    "SinglePassStructuredLLMBaseline",
    "SinglePassTripleItem",
]
