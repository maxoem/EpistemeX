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

import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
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
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    FewShotExemplar,
    PromptRegime,
)
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.models import EmbeddingModel, StructuredLLM
from episteme_contracts.runs import RunUsageSummary
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    IntensionalMode,
    IntensionalModeLiteral,
    SchemaConfig,
)
from pydantic import BaseModel, Field, ValidationError, field_validator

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
    "Optional L3 atom fields:\n"
    "- intensional_mode: one of 'asserted' (endorsed by author), 'attributed' "
    "(voiced by another speaker/opponent), 'suppositional' (conditional/counterfactual), "
    "or 'historical' (background context); defaults to 'asserted'.\n"
    "- attributed_to: optional speaker, opponent, author, or school name when "
    "intensional_mode is 'attributed' or 'historical'.\n"
    "Optional L3 relation fields:\n"
    "- id: optional local relation identifier enabling higher-order references.\n"
    "- premise_ids: optional ordered list of conjunctive premise atom IDs for "
    "linked multi-premise hyperedges.\n"
    "- undercuts_relation_id: optional target relation id when this relation is a "
    "second-order undercutter defeating another inference.\n"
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
    intensional_mode: IntensionalModeLiteral = "asserted"
    attributed_to: str | None = None

    @field_validator("intensional_mode", mode="before")
    @classmethod
    def _normalize_intensional_mode(cls, value: Any) -> IntensionalModeLiteral:
        """Normalize ``intensional_mode`` via the canonical contract enum."""
        return IntensionalMode.normalize_literal(value)


class SinglePassRelationItem(BaseModel):
    """Structured L3 theory relation item emitted by single-pass LLM extraction."""

    id: str | None = None
    source_id: str = ""
    target_id: str = ""
    relation_type: str
    confidence: float = 0.85
    premise_ids: list[str] = Field(default_factory=list)
    undercuts_relation_id: str | None = None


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


def _escape_format_braces(text: str) -> str:
    """Escape literal braces so injected framing/exemplars survive ``str.format``."""
    return text.replace("{", "{{").replace("}", "}}")


_ALLOWED_FEW_SHOT_SPLITS = frozenset({"train", "dev"})


def _validate_and_extract_few_shots(
    examples: Sequence[FewShotExemplar | Mapping[str, Any] | str] | None,
) -> tuple[tuple[FewShotExemplar, ...], tuple[str, ...], tuple[str, ...]]:
    """Validate few-shot provenance and serialize exemplars deterministically."""
    if not examples:
        return (), (), ()
    typed_exemplars: list[FewShotExemplar] = []
    doc_ids: set[str] = set()
    rendered: list[str] = []
    for item in examples:
        if isinstance(item, FewShotExemplar):
            typed_exemplars.append(item)
            doc_ids.add(item.doc_id)
            payload = {"input": item.input_text, "output": item.expected_output}
            rendered.append(json.dumps(payload, sort_keys=True, ensure_ascii=False))
        elif isinstance(item, str):
            stripped = item.strip()
            if stripped:
                rendered.append(stripped)
        elif isinstance(item, Mapping):
            raw_split = item.get("source_split")
            if (
                raw_split is not None
                and str(raw_split).strip() not in _ALLOWED_FEW_SHOT_SPLITS
            ):
                raise ValueError(
                    f"Test-split leakage detected: few-shot exemplar declares "
                    f"forbidden source_split {raw_split!r} "
                    f"(allowed: {sorted(_ALLOWED_FEW_SHOT_SPLITS)})."
                )
            raw_doc_id = item.get("doc_id")
            if isinstance(raw_doc_id, str) and raw_doc_id.strip():
                doc_ids.add(raw_doc_id.strip())
            rendered.append(json.dumps(dict(item), sort_keys=True, ensure_ascii=False))
        else:
            raise TypeError(
                f"Unsupported few-shot exemplar type: {type(item).__name__}"
            )
    return tuple(typed_exemplars), tuple(sorted(doc_ids)), tuple(rendered)


def _resolve_baseline_prompt_regime(
    *,
    prompt_regime: PromptRegime | None,
    task_framing: str | None,
    few_shot_examples: Sequence[Any] | None,
    has_custom_template: bool,
) -> PromptRegime:
    """Validate and resolve the active Tier-1 baseline ``PromptRegime``."""
    has_framing = isinstance(task_framing, str) and bool(task_framing.strip())
    has_few_shots = bool(few_shot_examples)
    if prompt_regime == "zero_tuning_schema_only":
        if has_framing or has_few_shots:
            raise ValueError(
                "zero_tuning_schema_only regime forbids task_framing and "
                "few_shot_examples on Tier-1 baselines."
            )
        return "zero_tuning_schema_only"
    if prompt_regime == "dev_adapted_prompt":
        if not (has_framing or has_few_shots or has_custom_template):
            raise ValueError(
                "dev_adapted_prompt regime requires task_framing, "
                "few_shot_examples, or a custom adapted prompt_template on "
                "Tier-1 baselines."
            )
        return "dev_adapted_prompt"
    if has_framing or has_few_shots:
        return "dev_adapted_prompt"
    return "zero_tuning_schema_only"


def _normalize_few_shot_examples(
    examples: Sequence[FewShotExemplar | Mapping[str, Any] | str] | None,
) -> tuple[str, ...]:
    """Serialize dev-split few-shot exemplars deterministically into strings."""
    _, _, rendered = _validate_and_extract_few_shots(examples)
    return rendered


def _render_few_shot_block(serialized_examples: Sequence[str]) -> str:
    """Format serialized few-shot exemplars into a labeled prompt section."""
    if not serialized_examples:
        return ""
    lines = ["Few-Shot Examples:"]
    for idx, example in enumerate(serialized_examples, start=1):
        lines.append(f"Example {idx}:\n{example}")
    return "\n\n".join(lines)


class _AdaptedPromptBundle:
    """Lightweight ``PromptBundleLike`` wrapper applying framing and few-shot text."""

    def __init__(
        self,
        *,
        direct_template: str,
        base_prompt_fp: Any,
        task_framing: str | None,
        few_shot_examples: tuple[str, ...],
    ) -> None:
        """Initialize the adapted prompt bundle."""
        self.direct_template = direct_template
        self._base_prompt_fp = base_prompt_fp
        self._task_framing = task_framing
        self._few_shot_examples = few_shot_examples

    def __str__(self) -> str:
        """Return ``direct_template`` so caches and loggers never hash object addresses."""
        return self.direct_template

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint capturing base prompt and adaptations."""
        return {
            "class": type(self).__name__,
            "base_prompt_fp": self._base_prompt_fp,
            "task_framing": self._task_framing,
            "few_shot_examples": list(self._few_shot_examples),
            "direct_template_fp": stable_fingerprint(self.direct_template),
        }


def _insert_few_shot_block(template: str, escaped_block: str) -> str:
    """Insert ``escaped_block`` immediately before the target ``{passage}`` section.

    Parameters
    ----------
    template : str
        Base prompt template (typically ending with ``Passage:\\n{passage}`` or
        ``Chunk:\\n{passage}``).
    escaped_block : str
        Format-brace-escaped ``Few-Shot Examples:`` prompt block.

    Returns
    -------
    str
        Template with the few-shot block placed prior to the target passage so
        instruction-following LLMs do not extract from trailing exemplars.
    """
    lines = template.rstrip().splitlines()
    passage_idx: int | None = None
    for idx in range(len(lines) - 1, -1, -1):
        if "{passage}" in lines[idx]:
            passage_idx = idx
            break
    if passage_idx is None:
        return f"{template.rstrip()}\n\n{escaped_block}"

    insert_idx = passage_idx
    if passage_idx > 0:
        prev = lines[passage_idx - 1].strip()
        if prev.endswith(":"):
            insert_idx = passage_idx - 1

    before = "\n".join(lines[:insert_idx]).rstrip()
    after = "\n".join(lines[insert_idx:]).lstrip("\n")
    parts = [p for p in (before, escaped_block, after) if p]
    return "\n\n".join(parts)


def _compose_adapted_prompt(
    prompt_bundle: str | PromptBundleLike,
    prompt_template: str,
    prompt_fp: Any,
    *,
    task_framing: str | None,
    few_shot_examples: Sequence[FewShotExemplar | Mapping[str, Any] | str] | None,
) -> tuple[str | PromptBundleLike, str, Any, str | None, tuple[str, ...]]:
    """Inject optional dev-split task framing and few-shots while preserving raw bundles."""
    clean_framing = (
        task_framing.strip()
        if isinstance(task_framing, str) and task_framing.strip()
        else None
    )
    serialized_examples = _normalize_few_shot_examples(few_shot_examples)
    if clean_framing is None and not serialized_examples:
        return prompt_bundle, prompt_template, prompt_fp, None, ()

    body = prompt_template.rstrip()
    if serialized_examples:
        few_shot_block = _render_few_shot_block(serialized_examples)
        body = _insert_few_shot_block(body, _escape_format_braces(few_shot_block))

    parts: list[str] = []
    if clean_framing is not None:
        parts.append(f"Task Framing:\n{_escape_format_braces(clean_framing)}")
    parts.append(body)
    adapted_template = "\n\n".join(parts) + "\n"

    adapted_bundle = _AdaptedPromptBundle(
        direct_template=adapted_template,
        base_prompt_fp=prompt_fp,
        task_framing=clean_framing,
        few_shot_examples=serialized_examples,
    )
    adapted_fp = adapted_bundle.fingerprint()
    if isinstance(prompt_bundle, str):
        return (
            adapted_template,
            adapted_template,
            adapted_fp,
            clean_framing,
            serialized_examples,
        )
    return (
        adapted_bundle,
        adapted_template,
        adapted_fp,
        clean_framing,
        serialized_examples,
    )


def compute_single_pass_prompt_fingerprint(
    *,
    prompt_template: str | PromptBundleLike | None = None,
    task_framing: str | None = None,
    few_shot_examples: Sequence[FewShotExemplar | Mapping[str, Any] | str]
    | None = None,
) -> str:
    """Compute the exact SHA-256 prompt digest emitted by :class:`SinglePassStructuredLLMBaseline`.

    Parameters
    ----------
    prompt_template : str or PromptBundleLike or None, optional
        Optional prompt template override; defaults to ``SINGLE_PASS_EXTRACTION_PROMPT``.
    task_framing : str or None, optional
        Optional task-framing instructions prepended to the prompt.
    few_shot_examples : Sequence or None, optional
        Optional dev/train few-shot exemplars inserted before ``{passage}``.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest.
    """
    base_bundle, base_template, base_fp = resolve_prompt_bundle(
        prompt_template, SINGLE_PASS_EXTRACTION_PROMPT
    )
    _, _, effective_fp, _, _ = _compose_adapted_prompt(
        base_bundle,
        base_template,
        base_fp,
        task_framing=task_framing,
        few_shot_examples=few_shot_examples,
    )
    if isinstance(effective_fp, str) and len(effective_fp) == 64:
        return effective_fp
    return stable_fingerprint(effective_fp)


def compute_flat_openie_prompt_fingerprint(
    *,
    prompt_template: str | PromptBundleLike | None = None,
    task_framing: str | None = None,
    few_shot_examples: Sequence[FewShotExemplar | Mapping[str, Any] | str]
    | None = None,
) -> str:
    """Compute the exact SHA-256 prompt digest emitted by :class:`FlatLLMOpenIEBaseline`.

    Parameters
    ----------
    prompt_template : str or PromptBundleLike or None, optional
        Optional prompt template override; defaults to ``FLAT_OPENIE_CHUNK_PROMPT``.
    task_framing : str or None, optional
        Optional task-framing instructions prepended to the prompt.
    few_shot_examples : Sequence or None, optional
        Optional dev/train few-shot exemplars inserted before ``{passage}``.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest.
    """
    base_bundle, base_template, base_fp = resolve_prompt_bundle(
        prompt_template, FLAT_OPENIE_CHUNK_PROMPT
    )
    _, _, effective_fp, _, _ = _compose_adapted_prompt(
        base_bundle,
        base_template,
        base_fp,
        task_framing=task_framing,
        few_shot_examples=few_shot_examples,
    )
    if isinstance(effective_fp, str) and len(effective_fp) == 64:
        return effective_fp
    return stable_fingerprint(effective_fp)


def _resolve_single_pass_relations(
    raw_relations: Sequence[SinglePassRelationItem],
    *,
    prefix: str,
    atom_id_map: Mapping[str, str],
) -> list[TheoryRelation]:
    """Resolve L3 relations deterministically via fixed-point ID resolution.

    Matches Stage-6 ``LLMACCClassifier`` semantics so multi-premise hyperedges
    (``premise_ids``) and second-order undercutters (``undercuts_relation_id``
    or relation-ID ``target_id``) resolve regardless of output ordering.
    """
    pending: list[tuple[int, SinglePassRelationItem]] = list(enumerate(raw_relations))
    emitted: list[TheoryRelation] = []
    local_rel_id_map: dict[str, str] = {}

    while pending:
        progressed = False
        next_pending: list[tuple[int, SinglePassRelationItem]] = []
        pending_rel_ids = {
            item.id.strip() for _, item in pending if item.id and item.id.strip()
        }
        for r_idx, rel in pending:
            raw_premises = (
                rel.premise_ids
                if rel.premise_ids
                else ([rel.source_id] if rel.source_id else [])
            )
            seen_premises: set[str] = set()
            mapped_premises: list[str] = []
            for raw_pid in raw_premises:
                pid = str(raw_pid).strip()
                if not pid or pid in seen_premises:
                    continue
                seen_premises.add(pid)
                mapped_premises.append(atom_id_map.get(pid, f"{prefix}::atom::{pid}"))
            if not mapped_premises:
                continue

            source_id = mapped_premises[0]
            premise_tuple = (
                tuple(mapped_premises)
                if len(mapped_premises) > 1 or bool(rel.premise_ids)
                else ()
            )

            raw_undercuts = (
                rel.undercuts_relation_id.strip()
                if isinstance(rel.undercuts_relation_id, str)
                and rel.undercuts_relation_id.strip()
                else None
            )
            undercuts_rel_id: str | None = None
            if raw_undercuts is not None:
                if raw_undercuts in local_rel_id_map:
                    undercuts_rel_id = local_rel_id_map[raw_undercuts]
                else:
                    next_pending.append((r_idx, rel))
                    continue

            raw_target = rel.target_id.strip() if isinstance(rel.target_id, str) else ""
            if raw_target in atom_id_map:
                target_id = atom_id_map[raw_target]
            elif raw_target in local_rel_id_map:
                target_id = local_rel_id_map[raw_target]
                if undercuts_rel_id is None:
                    undercuts_rel_id = target_id
            elif undercuts_rel_id is not None and not raw_target:
                target_id = undercuts_rel_id
            elif raw_target in pending_rel_ids:
                next_pending.append((r_idx, rel))
                continue
            elif raw_target:
                target_id = f"{prefix}::atom::{raw_target}"
            else:
                continue

            local_id = (
                rel.id.strip() if isinstance(rel.id, str) and rel.id.strip() else None
            )
            canonical_rel_id = f"{prefix}::rel::{local_id if local_id else r_idx}"
            theory_rel = TheoryRelation(
                id=canonical_rel_id,
                source_id=source_id,
                target_id=target_id,
                premise_ids=premise_tuple,
                undercuts_relation_id=undercuts_rel_id,
                relation_type=rel.relation_type,
                confidence=float(rel.confidence),
                scope="global",
            )
            emitted.append(theory_rel)
            if local_id is not None:
                local_rel_id_map[local_id] = theory_rel.relation_id
            progressed = True

        if not progressed:
            break
        pending = next_pending

    return emitted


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
    task_framing : str or None, optional
        Optional dev-adapted task-framing instructions prepended for ISSUE-182
        baseline prompt parity.
    few_shot_examples : Sequence of FewShotExemplar or Mapping or str or None, optional
        Optional dev-split few-shot exemplars appended to the prompt template.
    prompt_regime : PromptRegime or None, optional
        Explicit prompting regime governing validation and provenance tagging.
        Defaults to ``"dev_adapted_prompt"`` when framing or few-shots are
        supplied, otherwise ``"zero_tuning_schema_only"``.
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
        task_framing: str | None = None,
        few_shot_examples: (
            Sequence[FewShotExemplar | Mapping[str, Any] | str] | None
        ) = None,
        prompt_regime: PromptRegime | None = None,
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
        typed_exemplars, few_shot_doc_ids, _ = _validate_and_extract_few_shots(
            few_shot_examples
        )
        self._prompt_regime: PromptRegime = _resolve_baseline_prompt_regime(
            prompt_regime=prompt_regime,
            task_framing=task_framing,
            few_shot_examples=few_shot_examples,
            has_custom_template=prompt_template is not None,
        )
        self._few_shot_exemplars: tuple[FewShotExemplar, ...] = typed_exemplars
        self._few_shot_doc_ids: tuple[str, ...] = few_shot_doc_ids
        base_bundle, base_template, base_fp = resolve_prompt_bundle(
            prompt_template, SINGLE_PASS_EXTRACTION_PROMPT
        )
        (
            self._prompt_bundle,
            self._prompt_template,
            self._prompt_fp,
            self._task_framing,
            self._few_shot_examples,
        ) = _compose_adapted_prompt(
            base_bundle,
            base_template,
            base_fp,
            task_framing=task_framing,
            few_shot_examples=few_shot_examples,
        )
        self.decoding_strategy = decoding_strategy
        self._model_pricing = (
            {k: dict(v) for k, v in model_pricing.items()} if model_pricing else None
        )
        self.budgeter = budgeter or TokenBudgeter()
        self.name = name

    @classmethod
    def from_manifest(
        cls,
        *,
        models: ModelPortsLike,
        manifest_config: BenchmarkRunManifestConfig,
        schema: SchemaConfig | None = None,
        target_mode: Literal["theory_net", "knowledge_graph"] = "theory_net",
        base_dir: Path | None = None,
        decoding_strategy: str = "direct_constrained",
        model_pricing: Mapping[str, Mapping[str, float]] | None = None,
        budgeter: TokenBudgeter | None = None,
        name: str = "single_pass_structured_llm",
    ) -> SinglePassStructuredLLMBaseline:
        """Instantiate a baseline governed by ``manifest_config`` for parity.

        Parameters
        ----------
        models : ModelPortsLike
            Shared model ports carrying ``StructuredLLM``.
        manifest_config : BenchmarkRunManifestConfig
            Benchmark manifest declaring ``prompt_regime``, framing, and
            optional dev/train few-shots or bundle paths.
        schema : SchemaConfig or None, optional
            Active domain schema.
        target_mode : {"theory_net", "knowledge_graph"}, default "theory_net"
            Whether L3 atoms/relations are retained alongside L2 entities/triples.
        base_dir : Path or None, optional
            Base directory for resolving relative bundle/few-shot paths.
        decoding_strategy : str, default "direct_constrained"
            Constrained decoding strategy forwarded to ``predict_structured``.
        model_pricing : Mapping of str to Mapping of str to float or None, optional
            Optional USD per-1M token pricing overrides.
        budgeter : TokenBudgeter or None, optional
            Shared ``tiktoken`` counter used for fallback usage accounting.
        name : str, default "single_pass_structured_llm"
            Baseline identifier.

        Returns
        -------
        SinglePassStructuredLLMBaseline
            Baseline configured with identical regime, framing, and few-shots.
        """
        if manifest_config.prompt_regime == "zero_tuning_schema_only":
            return cls(
                models=models,
                schema=schema,
                target_mode=target_mode,
                prompt_regime="zero_tuning_schema_only",
                decoding_strategy=decoding_strategy,
                model_pricing=model_pricing,
                budgeter=budgeter,
                name=name,
            )

        from episteme_eval.orchestration.prompt_governance import (
            resolve_prompt_governance,
        )

        if (
            manifest_config.prompt_bundle_path
            or manifest_config.baseline_prompt_bundle_path
            or manifest_config.few_shots_path
        ):
            gov = resolve_prompt_governance(manifest_config, base_dir=base_dir)
            hydrated = gov.manifest_config
            prompt_tpl = gov.baseline_prompt_template
        else:
            hydrated = manifest_config
            prompt_tpl = None

        return cls(
            models=models,
            schema=schema,
            target_mode=target_mode,
            prompt_template=prompt_tpl,
            task_framing=hydrated.baseline_task_framing,
            few_shot_examples=hydrated.baseline_few_shot_exemplars or None,
            prompt_regime="dev_adapted_prompt",
            decoding_strategy=decoding_strategy,
            model_pricing=model_pricing,
            budgeter=budgeter,
            name=name,
        )

    @property
    def prompt_fingerprint(self) -> str:
        """Return deterministic SHA-256 hex digest of the effective prompt config."""
        if isinstance(self._prompt_fp, str) and len(self._prompt_fp) == 64:
            return self._prompt_fp
        return stable_fingerprint(self._prompt_fp)

    @property
    def prompt_regime(self) -> PromptRegime:
        """Return the validated prompting regime for this baseline."""
        return self._prompt_regime

    @property
    def task_framing(self) -> str | None:
        """Return injected task-framing instructions, if any."""
        return self._task_framing

    @property
    def few_shot_exemplars(self) -> tuple[FewShotExemplar, ...]:
        """Return typed dev/train few-shot exemplars injected into this baseline."""
        return self._few_shot_exemplars

    @property
    def few_shot_doc_ids(self) -> tuple[str, ...]:
        """Return sorted unique document IDs referenced by injected few-shots."""
        return self._few_shot_doc_ids

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable baseline fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "target_mode": self.target_mode,
            "prompt_regime": self._prompt_regime,
            "decoding_strategy": self.decoding_strategy,
            "prompt_fp": self._prompt_fp,
            "task_framing": self._task_framing,
            "few_shot_examples": list(self._few_shot_examples),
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
                                intensional_mode=atom.intensional_mode,
                                attributed_to=atom.attributed_to,
                            )
                        )
                    relations.extend(
                        _resolve_single_pass_relations(
                            parsed.relations,
                            prefix=prefix,
                            atom_id_map=atom_id_map,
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
            prompt_regime=self._prompt_regime,
            baseline_prompt_fp=self.prompt_fingerprint,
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
            metadata={
                "prompt_regime": self._prompt_regime,
                "baseline_prompt_fp": self.prompt_fingerprint,
                "few_shot_doc_ids": list(self._few_shot_doc_ids),
            },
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
    task_framing : str or None, optional
        Optional dev-adapted task-framing instructions prepended for ISSUE-182
        baseline prompt parity.
    few_shot_examples : Sequence of FewShotExemplar or Mapping or str or None, optional
        Optional dev-split few-shot exemplars appended to the prompt template.
    prompt_regime : PromptRegime or None, optional
        Explicit prompting regime governing validation and provenance tagging.
        Defaults to ``"dev_adapted_prompt"`` when framing or few-shots are
        supplied, otherwise ``"zero_tuning_schema_only"``.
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
        task_framing: str | None = None,
        few_shot_examples: (
            Sequence[FewShotExemplar | Mapping[str, Any] | str] | None
        ) = None,
        prompt_regime: PromptRegime | None = None,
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
        typed_exemplars, few_shot_doc_ids, _ = _validate_and_extract_few_shots(
            few_shot_examples
        )
        self._prompt_regime: PromptRegime = _resolve_baseline_prompt_regime(
            prompt_regime=prompt_regime,
            task_framing=task_framing,
            few_shot_examples=few_shot_examples,
            has_custom_template=prompt_template is not None,
        )
        self._few_shot_exemplars: tuple[FewShotExemplar, ...] = typed_exemplars
        self._few_shot_doc_ids: tuple[str, ...] = few_shot_doc_ids
        base_bundle, base_template, base_fp = resolve_prompt_bundle(
            prompt_template, FLAT_OPENIE_CHUNK_PROMPT
        )
        (
            self._prompt_bundle,
            self._prompt_template,
            self._prompt_fp,
            self._task_framing,
            self._few_shot_examples,
        ) = _compose_adapted_prompt(
            base_bundle,
            base_template,
            base_fp,
            task_framing=task_framing,
            few_shot_examples=few_shot_examples,
        )
        self.decoding_strategy = decoding_strategy
        self._model_pricing = (
            {k: dict(v) for k, v in model_pricing.items()} if model_pricing else None
        )
        self.budgeter = budgeter or TokenBudgeter()
        self.name = name

    @classmethod
    def from_manifest(
        cls,
        *,
        models: ModelPortsLike,
        manifest_config: BenchmarkRunManifestConfig,
        schema: SchemaConfig | None = None,
        base_dir: Path | None = None,
        decoding_strategy: str = "direct_constrained",
        model_pricing: Mapping[str, Mapping[str, float]] | None = None,
        budgeter: TokenBudgeter | None = None,
        name: str = "flat_llm_openie",
    ) -> FlatLLMOpenIEBaseline:
        """Instantiate an OpenIE baseline governed by ``manifest_config`` for parity.

        Parameters
        ----------
        models : ModelPortsLike
            Shared model ports carrying ``StructuredLLM``.
        manifest_config : BenchmarkRunManifestConfig
            Benchmark manifest declaring ``prompt_regime``, framing, and
            optional dev/train few-shots or bundle paths.
        schema : SchemaConfig or None, optional
            Active domain schema.
        base_dir : Path or None, optional
            Base directory for resolving relative bundle/few-shot paths.
        decoding_strategy : str, default "direct_constrained"
            Constrained decoding strategy forwarded to ``predict_structured``.
        model_pricing : Mapping of str to Mapping of str to float or None, optional
            Optional USD per-1M token pricing overrides.
        budgeter : TokenBudgeter or None, optional
            Shared ``tiktoken`` counter used for fallback usage accounting.
        name : str, default "flat_llm_openie"
            Baseline identifier.

        Returns
        -------
        FlatLLMOpenIEBaseline
            Baseline configured with identical regime, framing, and few-shots.
        """
        if manifest_config.prompt_regime == "zero_tuning_schema_only":
            return cls(
                models=models,
                schema=schema,
                prompt_regime="zero_tuning_schema_only",
                decoding_strategy=decoding_strategy,
                model_pricing=model_pricing,
                budgeter=budgeter,
                name=name,
            )

        from episteme_eval.orchestration.prompt_governance import (
            resolve_prompt_governance,
        )

        if (
            manifest_config.prompt_bundle_path
            or manifest_config.baseline_prompt_bundle_path
            or manifest_config.few_shots_path
        ):
            gov = resolve_prompt_governance(manifest_config, base_dir=base_dir)
            hydrated = gov.manifest_config
            prompt_tpl = gov.baseline_openie_prompt_template
        else:
            hydrated = manifest_config
            prompt_tpl = None

        return cls(
            models=models,
            schema=schema,
            prompt_template=prompt_tpl,
            task_framing=hydrated.baseline_task_framing,
            few_shot_examples=hydrated.baseline_few_shot_exemplars or None,
            prompt_regime="dev_adapted_prompt",
            decoding_strategy=decoding_strategy,
            model_pricing=model_pricing,
            budgeter=budgeter,
            name=name,
        )

    @property
    def prompt_fingerprint(self) -> str:
        """Return deterministic SHA-256 hex digest of the effective prompt config."""
        if isinstance(self._prompt_fp, str) and len(self._prompt_fp) == 64:
            return self._prompt_fp
        return stable_fingerprint(self._prompt_fp)

    @property
    def prompt_regime(self) -> PromptRegime:
        """Return the validated prompting regime for this baseline."""
        return self._prompt_regime

    @property
    def task_framing(self) -> str | None:
        """Return injected task-framing instructions, if any."""
        return self._task_framing

    @property
    def few_shot_exemplars(self) -> tuple[FewShotExemplar, ...]:
        """Return typed dev/train few-shot exemplars injected into this baseline."""
        return self._few_shot_exemplars

    @property
    def few_shot_doc_ids(self) -> tuple[str, ...]:
        """Return sorted unique document IDs referenced by injected few-shots."""
        return self._few_shot_doc_ids

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable baseline fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "prompt_regime": self._prompt_regime,
            "decoding_strategy": self.decoding_strategy,
            "prompt_fp": self._prompt_fp,
            "task_framing": self._task_framing,
            "few_shot_examples": list(self._few_shot_examples),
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
            prompt_regime=self._prompt_regime,
            baseline_prompt_fp=self.prompt_fingerprint,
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
            metadata={
                "prompt_regime": self._prompt_regime,
                "baseline_prompt_fp": self.prompt_fingerprint,
                "few_shot_doc_ids": list(self._few_shot_doc_ids),
            },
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
    "compute_flat_openie_prompt_fingerprint",
    "compute_single_pass_prompt_fingerprint",
]
