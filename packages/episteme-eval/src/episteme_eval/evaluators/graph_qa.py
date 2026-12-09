"""Schema-agnostic 5-condition Graph-QA and reasoning-lift evaluator.

Implements ``WP-4B`` (``ISSUE-134`` Phase A):
- Equal-token-budget 5-condition evaluation across ``closed_book``,
  ``dense_chunk``, ``knowledge_graph``, ``theory_graph``, and
  ``upper_bound`` (``GoldGraphOrOracleRetriever``).
- Memorization-ceiling mitigation via canonical ``ClosedBook`` stratification
  (QASPER/MuSiQue) and post-cutoff / counterfactual eligibility checks.
- Claim-scoped Symbolic-to-Reader Consistency (:math:`S_{\\text{con}}`) with
  explicit :math:`(\\theta_-, \\theta_+)` :math:`\\tau^*` discretization bands.
- RAG Grounding Triad (supporting-fact recall, signal-to-token density, NLI
  answer groundedness) + 2x2 reasoning-faithfulness matrix + 3-class verdict
  confusion matrix.
- Causal lift deltas (:math:`\\Delta_{\\text{mem}}`, :math:`\\Delta_{\\text{RAG}}`,
  :math:`\\Delta_{\\text{L3-L2}}`) and upper-bound gap decomposition
  (``graph_extraction_loss`` vs. ``oracle_passage_gap``) with document/query-level
  cluster block paired bootstrap 95% CIs, permutation p-values, and ``N < 20``
  low-power guardrails.
- Phase A Dialectical Conflict QA and Corrupted-Edge Noise-Transfer slices.

References
----------
.. [1] Dalvi, B., et al. (2021). Explaining Answers with Entailment Trees. *EMNLP*.
.. [2] Edge, D., et al. (2024). From Local to Global: A Graph RAG Approach. *arXiv:2404.16130*.
.. [3] Es, S., et al. (2024). RAGAS: Automated Evaluation of RAG. *EACL*.
.. [4] Haurel, M., Brun, A., & d'Aquin, M. (2026). Towards an Evaluation Framework
   for Generated Formal Knowledge. *ESWC Workshop* (CEUR-WS Vol. 4246).
.. [5] Kabal, O., et al. (2026). A Unified Benchmark for Evaluating KG Construction.
   *arXiv:2605.05476*.
.. [6] Turpin, M., et al. (2023). Language Models Don't Always Say What They Think. *NeurIPS*.
.. [7] Wu, J., et al. (2026). A Survey on KG-Augmented LLM Reasoning. *KAIS*, 68:261.
.. [8] Yeh, A. (2000). More Accurate Tests for Statistical Significance. *COLING*.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from episteme_contracts.domain import TheoryNet
from episteme_contracts.evaluation import (
    GRAPH_QA_VERDICTS,
    ConfidenceInterval,
    ConfusionMatrixResult,
    EvaluationDomain,
    EvaluationErrorBucket,
    EvaluationSliceResult,
    GraphAlignment,
    GraphQABenchmarkReference,
    GraphQAItem,
    GraphQAReaderAnswer,
    GraphQAVerdict,
    MetricValue,
    PairedMetricDelta,
    ReasoningFaithfulnessMatrix,
    RetrievedContext,
)
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.decision import DecisionEngine
from episteme_contracts.protocols.evaluation import (
    ContextRetriever,
    NLIVerifier,
    RetrievalView,
)
from episteme_contracts.protocols.models import EmbeddingModel, StructuredLLM
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig

from episteme_eval.alignment.scoring import normalize_text, token_jaccard
from episteme_eval.evaluators._metrics import evaluator_fp, make_metric
from episteme_eval.evaluators.confusion import (
    ClassificationRecord,
    compute_confusion_matrix_result,
    compute_reasoning_faithfulness_matrix,
)
from episteme_eval.hydration.snapshot import RunSnapshot
from episteme_eval.hydration.views import (
    SnapshotArgumentGraphView,
    SnapshotGroundingView,
    SnapshotKnowledgeGraphView,
    SnapshotTheoryNetView,
)
from episteme_eval.observability.decorators import PerspectiveAwareRetriever
from episteme_eval.retrievers.adapters import (
    ClosedBookZeroContextRetriever,
    DenseChunkContextRetriever,
    GoldGraphOrOracleRetriever,
    GraphQARetrieverSet,
    KnowledgeGraphSubgraphRetriever,
    TheoryGraphSubgraphRetriever,
)
from episteme_eval.retrievers.budget import TokenBudgeter
from episteme_eval.retrievers.perturbation import (
    corrupt_knowledge_graph_view,
    corrupt_theory_net_view,
)

GRAPH_QA_READER_PROMPT = (
    "You are a frozen, strictly grounded scientific reasoning reader. "
    "Answer the question using ONLY the provided context. Do not rely on "
    "unverified external assumptions. When asked for a discrete verdict, "
    "choose strictly from Supported, Refuted, or Insufficient Evidence, "
    "respecting suppositional hypotheses, intensional attribution, and "
    "D-QBAF equilibrium / confidence warnings."
)

_ARTICLES_RE = re.compile(r"\b(a|an|the)\b")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def discretize_tau_star(
    tau_star: float,
    *,
    theta_neg: float = 0.35,
    theta_pos: float = 0.65,
) -> GraphQAVerdict:
    """Discretize continuous D-QBAF :math:`\\tau^*` into a ternary verdict.

    Parameters
    ----------
    tau_star : float
        Converged dialectical equilibrium strength in ``[0.0, 1.0]``.
    theta_neg : float, default 0.35
        Upper threshold below or at which a claim is classified ``"Refuted"``.
    theta_pos : float, default 0.65
        Lower threshold at or above which a claim is classified ``"Supported"``.

    Returns
    -------
    GraphQAVerdict
        ``"Supported"``, ``"Refuted"``, or ``"Insufficient Evidence"``.
    """
    if not (0.0 <= theta_neg < theta_pos <= 1.0):
        raise ValueError(
            f"Require 0.0 <= theta_neg < theta_pos <= 1.0, got ({theta_neg}, {theta_pos})"
        )
    val = float(tau_star)
    if val >= theta_pos:
        return "Supported"
    if val <= theta_neg:
        return "Refuted"
    return "Insufficient Evidence"


def _qa_tokens(text: str) -> list[str]:
    """Normalize QA answer text and tokenize for EM and SQuAD-style token F1."""
    norm = normalize_text(text)
    norm = _ARTICLES_RE.sub(" ", norm)
    return [tok for tok in norm.split() if tok]


def compute_qa_exact_match(predicted_answer: str, gold_answer: str) -> float:
    """Return ``1.0`` if normalized predicted and gold answers match, else ``0.0``."""
    return (
        1.0
        if " ".join(_qa_tokens(predicted_answer)) == " ".join(_qa_tokens(gold_answer))
        else 0.0
    )


def compute_qa_token_f1(predicted_answer: str, gold_answer: str) -> float:
    """Compute SQuAD-style token-level F1 between ``predicted_answer`` and ``gold_answer``."""
    pred_toks = _qa_tokens(predicted_answer)
    gold_toks = _qa_tokens(gold_answer)
    if not pred_toks and not gold_toks:
        return 1.0
    if not pred_toks or not gold_toks:
        return 0.0
    common = Counter(pred_toks) & Counter(gold_toks)
    num_same = sum(common.values())
    if num_same == 0:
        return 0.0
    prec = float(num_same) / float(len(pred_toks))
    rec = float(num_same) / float(len(gold_toks))
    return round((2.0 * prec * rec) / (prec + rec), 6)


def compute_cluster_paired_delta_stats(
    cluster_pairs: Sequence[tuple[float, float, int]],
    *,
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 42,
    low_power_threshold: int = 20,
) -> tuple[float, ConfidenceInterval, float, bool]:
    """Compute cluster-paired delta, block bootstrap CI, and approximate randomization p-value.

    Resamples whole document/query clusters with replacement and pools per-cluster
    sufficient statistics (``(cand_sum, base_sum, item_count)``) before taking
    the difference of pooled means. Guards ``N < low_power_threshold`` by
    setting ``low_power=True`` and using percentile bootstrap (never BCa).

    Parameters
    ----------
    cluster_pairs : Sequence of tuple of (float, float, int)
        Per-cluster ``(candidate_score_sum, baseline_score_sum, item_count)``.
    confidence_level : float, default 0.95
        Nominal confidence interval coverage in ``(0, 1)``.
    resamples : int, default 10000
        Number of bootstrap and permutation replicates.
    seed : int, default 42
        Deterministic RNG seed.
    low_power_threshold : int, default 20
        Cluster count below which ``low_power`` is flagged ``True``.

    Returns
    -------
    tuple of (float, ConfidenceInterval, float, bool)
        ``(observed_delta, cluster_ci, two_sided_p_value, low_power)``.
    """
    if not (0.0 < confidence_level < 1.0):
        raise ValueError(
            f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
        )
    valid = [
        (float(c_sum), float(b_sum), int(cnt))
        for c_sum, b_sum, cnt in cluster_pairs
        if int(cnt) > 0
    ]
    num_clusters = len(valid)
    low_power = num_clusters < low_power_threshold
    if num_clusters == 0:
        return (
            0.0,
            ConfidenceInterval(
                lower=0.0,
                upper=0.0,
                confidence_level=confidence_level,
                method="cluster_bootstrap",
                resamples=0,
                low_power=True,
            ),
            1.0,
            True,
        )

    cand_arr = np.asarray([c[0] for c in valid], dtype=np.float64)
    base_arr = np.asarray([c[1] for c in valid], dtype=np.float64)
    cnt_arr = np.asarray([c[2] for c in valid], dtype=np.float64)

    total_n = float(cnt_arr.sum())
    obs_delta = float((cand_arr.sum() - base_arr.sum()) / total_n)

    if num_clusters == 1:
        rounded = round(obs_delta, 6)
        return (
            rounded,
            ConfidenceInterval(
                lower=rounded,
                upper=rounded,
                confidence_level=confidence_level,
                method="cluster_bootstrap",
                resamples=0,
                low_power=True,
            ),
            1.0,
            True,
        )

    n_resamples = max(100, int(resamples))
    rng = np.random.default_rng(seed)
    chunk_size = 2000
    boot_deltas = np.empty(n_resamples, dtype=np.float64)
    diff_arr = cand_arr - base_arr
    offset = 0
    while offset < n_resamples:
        batch = min(chunk_size, n_resamples - offset)
        idx = rng.integers(0, num_clusters, size=(batch, num_clusters))
        boot_num = diff_arr[idx].sum(axis=1)
        boot_den = cnt_arr[idx].sum(axis=1)
        boot_deltas[offset : offset + batch] = np.where(
            boot_den > 0.0, boot_num / boot_den, 0.0
        )
        offset += batch

    gamma = 1.0 - confidence_level
    ci_lower = float(np.quantile(boot_deltas, gamma / 2.0))
    ci_upper = float(np.quantile(boot_deltas, 1.0 - gamma / 2.0))

    # Paired approximate randomization (Yeh, 2000) across clusters
    perm_rng = np.random.default_rng(seed + 1)
    exceed = 0
    obs_abs = abs(obs_delta)
    offset = 0
    while offset < n_resamples:
        batch = min(chunk_size, n_resamples - offset)
        signs = perm_rng.choice(
            np.asarray([-1.0, 1.0], dtype=np.float64),
            size=(batch, num_clusters),
        )
        perm_deltas = (diff_arr * signs).sum(axis=1) / total_n
        exceed += int(np.sum(np.abs(perm_deltas) >= obs_abs - 1e-12))
        offset += batch
    p_value = float(exceed + 1) / float(n_resamples + 1)

    return (
        round(obs_delta, 6),
        ConfidenceInterval(
            lower=round(ci_lower, 6),
            upper=round(ci_upper, 6),
            confidence_level=confidence_level,
            method="cluster_bootstrap",
            resamples=n_resamples,
            low_power=low_power,
        ),
        round(min(1.0, p_value), 6),
        low_power,
    )


def _component_fp(obj: Any) -> Any:
    """Return deterministic fingerprint for optional ``Fingerprintable`` collaborators."""
    if obj is None:
        return None
    if isinstance(obj, Fingerprintable):
        return obj.fingerprint()
    return {"class": type(obj).__name__}


@dataclass(frozen=True, slots=True)
class _ItemConditionOutcome:
    """Per-item evaluation outcome under a single retrieval condition."""

    item: GraphQAItem
    context: RetrievedContext
    answer: GraphQAReaderAnswer
    exact_match: float
    token_f1: float
    nli_entailment: float | None
    verdict_correct: float | None
    primary_correct: float
    supporting_fact_recall: float | None
    matched_supporting_fact_count: int
    answer_groundedness: float
    trace_grounded: bool


class GraphQAReasoningEvaluator:
    """Schema-agnostic 5-condition Graph-QA & reasoning-lift evaluator (Phase A).

    Evaluates a frozen deterministic Reader :class:`StructuredLLM`
    (``temperature=0.0``) across equal-``max_tokens`` conditions:
    ``closed_book``, ``dense_chunk``, ``knowledge_graph``, ``theory_graph``,
    and ``upper_bound`` (:class:`GoldGraphOrOracleRetriever`).

    Parameters
    ----------
    reader_llm : StructuredLLM
        Frozen Reader LLM typed strictly to :class:`StructuredLLM`.
    nli_verifier : NLIVerifier or None, optional
        Optional external frozen 3-class :class:`NLIVerifier` for entailment
        scoring and RAG answer groundedness. Must never be a pipeline
        ``DecisionEngine``.
    retrievers : GraphQARetrieverSet or None, optional
        Optional explicit bundle of controlled retrievers. When omitted,
        retrievers are constructed from ``predicted`` in :meth:`evaluate`.
    embedding_model : EmbeddingModel or None, optional
        Optional shared embedding model used to construct retrievers when
        ``predicted`` is a ``RunSnapshot`` or ``RetrievalView`` and for
        query-to-atom alignment in :math:`S_{\\text{con}}`.
    schema : SchemaConfig or None, optional
        Active schema governing D-QBAF polarities.
    budgeter : TokenBudgeter or None, optional
        Shared token budgeter used when constructing default retrievers.
    max_tokens : int, default 512
        Shared context token budget :math:`B_{\\text{ctx}}` enforced across all
        conditions.
    tau_refuted_threshold : float, default 0.35
        Upper :math:`\\tau^*` threshold :math:`\\theta_-` for ``"Refuted"``.
    tau_supported_threshold : float, default 0.65
        Lower :math:`\\tau^*` threshold :math:`\\theta_+` for ``"Supported"``.
    nli_entailment_threshold : float, default 0.50
        Minimum NLI entailment probability treating an answer/claim as entailed.
    token_f1_correct_threshold : float, default 0.80
        Token-F1 threshold treating an open-ended answer as correct alongside EM.
    closed_book_saturation_threshold : float, default 0.50
        Threshold above which ``closed_book_memorization_saturated`` is flagged.
    confidence_level : float, default 0.95
        Nominal confidence level for cluster-paired bootstrap CIs.
    bootstrap_resamples : int, default 10000
        Number of cluster bootstrap / randomization replicates.
    bootstrap_seed : int, default 42
        Deterministic seed for bootstrap and randomization tests.
    min_cluster_count : int, default 20
        Minimum document/query cluster count below which ``low_power=True``.
    noise_corruption_rate : float, default 0.10
        Default synthetic corruption fraction when evaluating a ``RunSnapshot``
        with ``run_noise_transfer_slice=True``.
    run_noise_transfer_slice : bool, default False
        Whether to automatically synthesize corrupted L2/L3 views when
        evaluating a ``RunSnapshot`` or ``RetrievalView``.
    name : str, default "graph_qa_reasoning"
        Evaluator identifier emitted in :class:`EvaluationSliceResult`.
    """

    domain: EvaluationDomain = EvaluationDomain.EXTRINSIC_RETRIEVAL

    def __init__(
        self,
        *,
        reader_llm: StructuredLLM,
        nli_verifier: NLIVerifier | None = None,
        retrievers: GraphQARetrieverSet | None = None,
        embedding_model: EmbeddingModel | None = None,
        schema: SchemaConfig | None = None,
        budgeter: TokenBudgeter | None = None,
        max_tokens: int = 512,
        tau_refuted_threshold: float = 0.35,
        tau_supported_threshold: float = 0.65,
        nli_entailment_threshold: float = 0.50,
        token_f1_correct_threshold: float = 0.80,
        closed_book_saturation_threshold: float = 0.50,
        confidence_level: float = 0.95,
        bootstrap_resamples: int = 10_000,
        bootstrap_seed: int = 42,
        min_cluster_count: int = 20,
        noise_corruption_rate: float = 0.10,
        run_noise_transfer_slice: bool = False,
        name: str = "graph_qa_reasoning",
    ) -> None:
        """Initialize the 5-condition schema-agnostic Graph-QA reasoning evaluator."""
        if not isinstance(reader_llm, StructuredLLM):
            raise TypeError(
                "GraphQAReasoningEvaluator requires a reader_llm implementing StructuredLLM."
            )
        if nli_verifier is not None and (
            isinstance(nli_verifier, DecisionEngine)
            or type(nli_verifier).__module__.startswith("episteme_pipeline.decision")
        ):
            raise ValueError(
                "Circular validation forbidden: GraphQAReasoningEvaluator must use an "
                "external frozen NLIVerifier, never the pipeline's DecisionEngine."
            )
        if max_tokens <= 0:
            raise ValueError(f"max_tokens must be > 0, got {max_tokens}")
        if not (0.0 <= tau_refuted_threshold < tau_supported_threshold <= 1.0):
            raise ValueError(
                "Require 0.0 <= tau_refuted_threshold < tau_supported_threshold <= 1.0."
            )
        if not (0.0 < confidence_level < 1.0):
            raise ValueError(
                f"confidence_level must lie strictly in (0, 1), got {confidence_level}"
            )

        self.reader_llm = reader_llm
        self.nli_verifier = nli_verifier
        self.retrievers = retrievers
        self.embedding_model = embedding_model
        self.schema = schema or DEFAULT_SCHEMA
        self.budgeter = budgeter or TokenBudgeter()
        self.max_tokens = int(max_tokens)
        self.tau_refuted_threshold = float(tau_refuted_threshold)
        self.tau_supported_threshold = float(tau_supported_threshold)
        self.nli_entailment_threshold = float(nli_entailment_threshold)
        self.token_f1_correct_threshold = float(token_f1_correct_threshold)
        self.closed_book_saturation_threshold = float(closed_book_saturation_threshold)
        self.confidence_level = float(confidence_level)
        self.bootstrap_resamples = max(100, int(bootstrap_resamples))
        self.bootstrap_seed = int(bootstrap_seed)
        self.min_cluster_count = max(1, int(min_cluster_count))
        self.noise_corruption_rate = float(noise_corruption_rate)
        self.run_noise_transfer_slice = bool(run_noise_transfer_slice)
        self.name = name

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable evaluator fingerprint."""
        return {
            "class": type(self).__name__,
            "name": self.name,
            "domain": self.domain.value,
            "reader_llm": _component_fp(self.reader_llm),
            "nli_verifier": _component_fp(self.nli_verifier),
            "retrievers": (
                self.retrievers.fingerprint() if self.retrievers is not None else None
            ),
            "embedding_model": _component_fp(self.embedding_model),
            "schema_version": self.schema.version,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "budgeter": self.budgeter.fingerprint(),
            "max_tokens": self.max_tokens,
            "tau_refuted_threshold": self.tau_refuted_threshold,
            "tau_supported_threshold": self.tau_supported_threshold,
            "nli_entailment_threshold": self.nli_entailment_threshold,
            "token_f1_correct_threshold": self.token_f1_correct_threshold,
            "closed_book_saturation_threshold": self.closed_book_saturation_threshold,
            "confidence_level": self.confidence_level,
            "bootstrap_resamples": self.bootstrap_resamples,
            "bootstrap_seed": self.bootstrap_seed,
            "min_cluster_count": self.min_cluster_count,
            "noise_corruption_rate": self.noise_corruption_rate,
            "run_noise_transfer_slice": self.run_noise_transfer_slice,
        }

    @staticmethod
    def _normalize_reference(
        reference: GraphQABenchmarkReference | Sequence[GraphQAItem],
    ) -> GraphQABenchmarkReference:
        """Normalize raw query sequences into :class:`GraphQABenchmarkReference`."""
        if isinstance(reference, GraphQABenchmarkReference):
            return reference
        return GraphQABenchmarkReference(items=tuple(reference))

    async def _resolve_retrievers(
        self,
        predicted: GraphQARetrieverSet | RunSnapshot | RetrievalView,
        ref: GraphQABenchmarkReference,
    ) -> GraphQARetrieverSet:
        """Resolve the 5-condition :class:`GraphQARetrieverSet` from ``predicted``."""
        if self.retrievers is not None:
            return self.retrievers
        if isinstance(predicted, GraphQARetrieverSet):
            return predicted
        if self.embedding_model is None:
            raise ValueError(
                "GraphQAReasoningEvaluator requires either an explicit "
                "GraphQARetrieverSet or an EmbeddingModel to build retrievers "
                "from RunSnapshot / RetrievalView."
            )
        corruption_rate = (
            self.noise_corruption_rate if self.run_noise_transfer_slice else 0.0
        )
        if isinstance(predicted, RunSnapshot):
            return GraphQARetrieverSet.from_snapshot(
                predicted,
                embedding_model=self.embedding_model,
                reference=ref,
                budgeter=self.budgeter,
                corruption_rate=corruption_rate,
                corruption_seed=self.bootstrap_seed,
            )
        if isinstance(predicted, RetrievalView):
            return await self._build_retrievers_from_retrieval_view(predicted, ref)
        raise TypeError(
            f"Unsupported predicted input '{type(predicted).__name__}'; expected "
            "GraphQARetrieverSet, RunSnapshot, or RetrievalView."
        )

    async def _build_retrievers_from_retrieval_view(
        self,
        predicted: RetrievalView,
        ref: GraphQABenchmarkReference,
    ) -> GraphQARetrieverSet:
        """Build 5 controlled retrievers from a generic :class:`RetrievalView`."""
        assert self.embedding_model is not None
        reader = predicted.graph_reader()
        chunks = await reader.get_chunks()
        entities = await reader.get_entities()
        triples = await reader.get_all_entity_triples()
        atoms = await reader.get_theory_atoms()
        relations = await reader.get_all_theory_relations()

        grounding_view = SnapshotGroundingView(chunks=chunks)
        kg_view = SnapshotKnowledgeGraphView(
            entities=entities,
            local_triples=[t for t in triples if t.scope == "local"],
            global_triples=[t for t in triples if t.scope != "local"],
        )
        tn_view = SnapshotTheoryNetView(
            theory_net=TheoryNet(atoms=list(atoms), relations=list(relations)),
            schema=self.schema,
        )
        arg_view = SnapshotArgumentGraphView(
            atoms=atoms, relations=relations, schema=self.schema
        )

        upper_bound: ContextRetriever | None = None
        if any(it.gold_passages or it.supporting_facts for it in ref.items):
            upper_bound = GoldGraphOrOracleRetriever.from_qa_items(
                ref.items, budgeter=self.budgeter
            )

        corrupted_kg: ContextRetriever | None = None
        corrupted_tn: ContextRetriever | None = None
        if self.run_noise_transfer_slice and self.noise_corruption_rate > 0.0:
            c_kg, _ = corrupt_knowledge_graph_view(
                kg_view,
                corruption_rate=self.noise_corruption_rate,
                seed=self.bootstrap_seed,
            )
            c_tn, c_arg, _ = corrupt_theory_net_view(
                tn_view,
                corruption_rate=self.noise_corruption_rate,
                seed=self.bootstrap_seed,
                schema=self.schema,
            )
            corrupted_kg = KnowledgeGraphSubgraphRetriever(
                kg_view=c_kg,
                embedding_model=self.embedding_model,
                grounding_view=grounding_view,
                budgeter=self.budgeter,
            )
            corrupted_tn = TheoryGraphSubgraphRetriever(
                theory_net_view=c_tn,
                embedding_model=self.embedding_model,
                argument_view=c_arg,
                kg_view=kg_view,
                schema=self.schema,
                recompute_qbaf=False,
                budgeter=self.budgeter,
            )

        return GraphQARetrieverSet(
            closed_book=ClosedBookZeroContextRetriever(budgeter=self.budgeter),
            dense_chunk=DenseChunkContextRetriever(
                grounding_view=grounding_view,
                embedding_model=self.embedding_model,
                retrieval_view=predicted,
                budgeter=self.budgeter,
            ),
            knowledge_graph=KnowledgeGraphSubgraphRetriever(
                kg_view=kg_view,
                embedding_model=self.embedding_model,
                grounding_view=grounding_view,
                budgeter=self.budgeter,
            ),
            theory_graph=TheoryGraphSubgraphRetriever(
                theory_net_view=tn_view,
                embedding_model=self.embedding_model,
                argument_view=arg_view,
                kg_view=kg_view,
                schema=self.schema,
                budgeter=self.budgeter,
            ),
            upper_bound=upper_bound,
            corrupted_knowledge_graph=corrupted_kg,
            corrupted_theory_graph=corrupted_tn,
        )

    async def _retrieve_with_budget_guard(
        self,
        retriever: ContextRetriever,
        item: GraphQAItem,
    ) -> RetrievedContext:
        """Invoke ``retriever.retrieve_context`` and enforce ``token_count <= max_tokens``."""
        if isinstance(retriever, PerspectiveAwareRetriever):
            ctx = await retriever.retrieve_context_for_perspective(
                item.query,
                max_tokens=self.max_tokens,
                perspective=item.perspective,
            )
        else:
            ctx = await retriever.retrieve_context(
                item.query,
                max_tokens=self.max_tokens,
            )
        if ctx.token_count > self.max_tokens:
            raise ValueError(
                f"Retriever '{ctx.retriever_kind}' violated max_tokens={self.max_tokens} "
                f"budget on query '{item.query_id}': emitted {ctx.token_count} tokens."
            )
        return ctx

    def _compute_supporting_fact_recall(
        self, item: GraphQAItem, ctx: RetrievedContext
    ) -> tuple[float | None, int]:
        """Compute fraction of ``item.supporting_facts`` recovered in ``ctx``."""
        if not item.supporting_facts:
            return None, 0
        if not ctx.serialized_context.strip() and not ctx.retrieved_text_spans:
            return 0.0, 0
        haystack = normalize_text(
            " ".join([*ctx.retrieved_text_spans, ctx.serialized_context])
        )
        span_norms = [normalize_text(s) for s in ctx.retrieved_text_spans if s.strip()]
        hits = 0
        for fact in item.supporting_facts:
            fact_norm = normalize_text(fact)
            if not fact_norm:
                continue
            if fact_norm in haystack:
                hits += 1
                continue
            if any(token_jaccard(fact_norm, span) >= 0.65 for span in span_norms):
                hits += 1
        return float(hits) / float(len(item.supporting_facts)), hits

    def _score_trace_groundedness(
        self, answer: GraphQAReaderAnswer, ctx: RetrievedContext
    ) -> tuple[float, bool]:
        """Score fraction of Reader claims entailed solely by ``ctx.serialized_context``."""
        trace_source = answer.reasoning_trace.strip() or answer.answer.strip()
        if not trace_source:
            return 1.0, True
        if not ctx.serialized_context.strip():
            # Zero-context answer cannot be grounded in retrieved evidence
            return 0.0, False

        claims = [
            seg.strip() for seg in _SENTENCE_SPLIT_RE.split(trace_source) if seg.strip()
        ]
        if not claims:
            claims = [trace_source]

        if self.nli_verifier is not None:
            scores = self.nli_verifier.predict_nli(
                [(ctx.serialized_context, claim) for claim in claims]
            )
            entailed = [
                1.0 if float(ent) >= self.nli_entailment_threshold else 0.0
                for ent, _, _ in scores
            ]
        else:
            ctx_norm = normalize_text(ctx.serialized_context)
            entailed = [
                1.0
                if (
                    normalize_text(claim) in ctx_norm
                    or token_jaccard(claim, ctx.serialized_context) >= 0.35
                )
                else 0.0
                for claim in claims
            ]
        frac = sum(entailed) / float(len(entailed))
        return round(frac, 6), (frac >= 0.5)

    async def _evaluate_condition(
        self,
        condition_name: str,
        retriever: ContextRetriever,
        items: Sequence[GraphQAItem],
    ) -> list[_ItemConditionOutcome]:
        """Run all ``items`` through one ``ContextRetriever`` and the frozen Reader LLM."""
        outcomes: list[_ItemConditionOutcome] = []
        for item in items:
            ctx = await self._retrieve_with_budget_guard(retriever, item)
            prompt_args: dict[str, Any] = {
                "query_id": item.query_id,
                "query": item.query,
                "context": ctx.serialized_context,
                "retriever_kind": ctx.retriever_kind,
                "condition_name": condition_name,
                "perspective": item.perspective,
                "expected_verdict_options": (
                    GRAPH_QA_VERDICTS
                    if item.expected_conclusion_polarity is not None
                    else ()
                ),
            }
            reader_ans = await self.reader_llm.predict_structured(
                GraphQAReaderAnswer,
                GRAPH_QA_READER_PROMPT,
                llm_kwargs={"temperature": 0.0},
                **prompt_args,
            )
            em = compute_qa_exact_match(reader_ans.answer, item.gold_answer)
            f1 = compute_qa_token_f1(reader_ans.answer, item.gold_answer)

            nli_ent: float | None = None
            if self.nli_verifier is not None:
                prem = (
                    f"{reader_ans.answer}. {reader_ans.reasoning_trace}".strip()
                    if reader_ans.reasoning_trace.strip()
                    else reader_ans.answer
                )
                hyp = item.gold_answer
                probs = self.nli_verifier.predict_nli([(prem, hyp)])
                nli_ent = float(probs[0][0]) if probs else 0.0

            verdict_corr: float | None = None
            if item.expected_conclusion_polarity is not None:
                verdict_corr = (
                    1.0
                    if reader_ans.verdict == item.expected_conclusion_polarity
                    else 0.0
                )

            if verdict_corr is not None:
                primary = verdict_corr
            elif (
                em >= 1.0
                or f1 >= self.token_f1_correct_threshold
                or nli_ent is not None
                and nli_ent >= self.nli_entailment_threshold
            ):
                primary = 1.0
            else:
                primary = 0.0

            sf_recall, sf_hits = self._compute_supporting_fact_recall(item, ctx)
            groundedness, trace_grounded = self._score_trace_groundedness(
                reader_ans, ctx
            )
            outcomes.append(
                _ItemConditionOutcome(
                    item=item,
                    context=ctx,
                    answer=reader_ans,
                    exact_match=em,
                    token_f1=f1,
                    nli_entailment=nli_ent,
                    verdict_correct=verdict_corr,
                    primary_correct=primary,
                    supporting_fact_recall=sf_recall,
                    matched_supporting_fact_count=sf_hits,
                    answer_groundedness=groundedness,
                    trace_grounded=trace_grounded,
                )
            )
        return outcomes

    async def _resolve_target_atom_tau(
        self,
        outcome: _ItemConditionOutcome,
        *,
        alignment: GraphAlignment | None,
    ) -> tuple[str | None, float | None]:
        """Resolve claim-scoped target atom ID and :math:`\\tau^*` from ``outcome.context``."""
        raw_tau_map = outcome.context.metadata.get("atom_tau_stars")
        if not isinstance(raw_tau_map, Mapping) or not raw_tau_map:
            return None, None
        tau_map: dict[str, float] = {str(k): float(v) for k, v in raw_tau_map.items()}

        target_id = outcome.item.target_atom_id
        if target_id is not None:
            if target_id in tau_map:
                return target_id, tau_map[target_id]
            if alignment is not None:
                mapped_pred = alignment.pred_id_for_ref(target_id)
                if mapped_pred is not None and mapped_pred in tau_map:
                    return mapped_pred, tau_map[mapped_pred]
                mapped_ref = alignment.ref_id_for_pred(target_id)
                if mapped_ref is not None and mapped_ref in tau_map:
                    return mapped_ref, tau_map[mapped_ref]
            return None, None

        raw_texts = outcome.context.metadata.get("atom_texts")
        if not isinstance(raw_texts, Mapping) or not raw_texts:
            return None, None
        candidates = [
            (str(aid), str(txt))
            for aid, txt in raw_texts.items()
            if str(aid) in tau_map
        ]
        if not candidates:
            return None, None

        query_text = outcome.item.target_claim_text or outcome.item.query
        best_aid: str | None = None
        best_score = -1.0
        if self.embedding_model is not None:
            q_vec = await self.embedding_model.aget_text_embedding(query_text)
            c_vecs = await self.embedding_model.aget_text_embedding_batch(
                [txt for _, txt in candidates]
            )
            q_arr = np.asarray(q_vec, dtype=np.float64)
            q_norm = float(np.linalg.norm(q_arr))
            for (aid, txt), c_vec in zip(candidates, c_vecs, strict=True):
                c_arr = np.asarray(c_vec, dtype=np.float64)
                c_norm = float(np.linalg.norm(c_arr))
                cos = (
                    float(np.dot(q_arr, c_arr)) / (q_norm * c_norm)
                    if q_norm > 1e-12 and c_norm > 1e-12
                    else 0.0
                )
                score = 0.7 * cos + 0.3 * token_jaccard(query_text, txt)
                if score > best_score:
                    best_score = score
                    best_aid = aid
        else:
            for aid, txt in candidates:
                score = token_jaccard(query_text, txt)
                if score > best_score:
                    best_score = score
                    best_aid = aid

        if best_aid is not None and best_score >= 0.20:
            return best_aid, tau_map[best_aid]
        return None, None

    async def _compute_s_con(
        self,
        outcomes: Sequence[_ItemConditionOutcome],
        *,
        alignment: GraphAlignment | None,
    ) -> tuple[float | None, float, int, int, ConfusionMatrixResult | None]:
        """Compute claim-scoped Symbolic-to-Reader Consistency :math:`S_{\\text{con}}`."""
        scoped = [
            o
            for o in outcomes
            if o.item.expected_conclusion_polarity is not None
            or o.item.target_atom_id is not None
        ]
        if not scoped:
            return None, 0.0, 0, 0, None

        agreements: list[float] = []
        overrides = 0
        records: list[ClassificationRecord] = []
        for outcome in scoped:
            if outcome.answer.verdict is None:
                continue
            _, tau_val = await self._resolve_target_atom_tau(
                outcome, alignment=alignment
            )
            if tau_val is None:
                continue
            sym_verdict = discretize_tau_star(
                tau_val,
                theta_neg=self.tau_refuted_threshold,
                theta_pos=self.tau_supported_threshold,
            )
            agreed = outcome.answer.verdict == sym_verdict
            agreements.append(1.0 if agreed else 0.0)
            if not agreed:
                overrides += 1
            records.append(
                ClassificationRecord(
                    item_id=outcome.item.query_id,
                    gold_label=sym_verdict,
                    pred_label=outcome.answer.verdict,
                    evidence_grounded=outcome.trace_grounded,
                )
            )

        coverage = float(len(agreements)) / float(len(scoped)) if scoped else 0.0
        if not agreements:
            return None, round(coverage, 6), 0, len(scoped), None
        s_con = sum(agreements) / float(len(agreements))
        cm = compute_confusion_matrix_result(
            "symbolic_vs_reader_verdict",
            records,
            GRAPH_QA_VERDICTS,
        )
        return round(s_con, 6), round(coverage, 6), overrides, len(scoped), cm

    @staticmethod
    def _cluster_pairs_for_delta(
        cand_outcomes: Sequence[_ItemConditionOutcome],
        base_outcomes: Sequence[_ItemConditionOutcome],
        *,
        subset_mask: Sequence[bool] | None = None,
    ) -> list[tuple[float, float, int]]:
        """Aggregate per-cluster ``(cand_sum, base_sum, count)`` sufficient statistics."""
        grouped_cand: dict[str, list[float]] = defaultdict(list)
        grouped_base: dict[str, list[float]] = defaultdict(list)
        for idx, (c_out, b_out) in enumerate(
            zip(cand_outcomes, base_outcomes, strict=True)
        ):
            if subset_mask is not None and not subset_mask[idx]:
                continue
            cluster_id = c_out.item.document_id or c_out.item.query_id
            grouped_cand[cluster_id].append(c_out.primary_correct)
            grouped_base[cluster_id].append(b_out.primary_correct)
        return [
            (
                sum(grouped_cand[cid]),
                sum(grouped_base[cid]),
                len(grouped_cand[cid]),
            )
            for cid in sorted(grouped_cand)
        ]

    def _paired_delta(
        self,
        metric_name: str,
        cand_outcomes: Sequence[_ItemConditionOutcome],
        base_outcomes: Sequence[_ItemConditionOutcome],
        *,
        higher_is_better: bool = True,
        subset_mask: Sequence[bool] | None = None,
    ) -> tuple[MetricValue, PairedMetricDelta]:
        """Compute cluster-paired delta ``MetricValue`` and ``PairedMetricDelta``."""
        pairs = self._cluster_pairs_for_delta(
            cand_outcomes, base_outcomes, subset_mask=subset_mask
        )
        delta, ci, p_val, low_power = compute_cluster_paired_delta_stats(
            pairs,
            confidence_level=self.confidence_level,
            resamples=self.bootstrap_resamples,
            seed=self.bootstrap_seed,
            low_power_threshold=self.min_cluster_count,
        )
        cand_vals = [
            c.primary_correct
            for idx, c in enumerate(cand_outcomes)
            if subset_mask is None or subset_mask[idx]
        ]
        base_vals = [
            b.primary_correct
            for idx, b in enumerate(base_outcomes)
            if subset_mask is None or subset_mask[idx]
        ]
        cand_mean = sum(cand_vals) / float(len(cand_vals)) if cand_vals else 0.0
        base_mean = sum(base_vals) / float(len(base_vals)) if base_vals else 0.0
        if not low_power and p_val < 0.05 and abs(delta) > 1e-12:
            if (delta > 0.0 and higher_is_better) or (
                delta < 0.0 and not higher_is_better
            ):
                winner: Literal["baseline", "candidate", "tie"] = "candidate"
            else:
                winner = "baseline"
        else:
            winner = "tie"

        mv = make_metric(
            metric_name,
            self.domain,
            delta,
            higher_is_better=higher_is_better,
            unit="delta",
            ci=ci,
            sample_size=len(pairs),
            low_power=low_power,
        )
        pmd = PairedMetricDelta(
            metric_name=metric_name,
            domain=self.domain,
            baseline_value=round(base_mean, 6),
            candidate_value=round(cand_mean, 6),
            delta=delta,
            higher_is_better=higher_is_better,
            ci=ci,
            p_value=p_val,
            low_power=low_power,
            winner=winner,
        )
        return mv, pmd

    @staticmethod
    def _summarize_condition(
        outcomes: Sequence[_ItemConditionOutcome],
    ) -> dict[str, float]:
        """Compute aggregate accuracy, EM, F1, NLI, tokens, and RAG Triad stats."""
        n = len(outcomes)
        if n == 0:
            return {
                "accuracy": 0.0,
                "exact_match": 0.0,
                "token_f1": 0.0,
                "nli_entailment_accuracy": 0.0,
                "mean_context_tokens": 0.0,
                "context_supporting_fact_recall": 0.0,
                "signal_to_token_density": 0.0,
                "answer_groundedness": 0.0,
            }
        acc = sum(o.primary_correct for o in outcomes) / float(n)
        em = sum(o.exact_match for o in outcomes) / float(n)
        f1 = sum(o.token_f1 for o in outcomes) / float(n)
        nli_vals = [o.nli_entailment for o in outcomes if o.nli_entailment is not None]
        nli_mean = sum(nli_vals) / float(len(nli_vals)) if nli_vals else 0.0
        tot_tokens = sum(o.context.token_count for o in outcomes)
        mean_tokens = float(tot_tokens) / float(n)
        sf_vals = [
            o.supporting_fact_recall
            for o in outcomes
            if o.supporting_fact_recall is not None
        ]
        sf_recall = sum(sf_vals) / float(len(sf_vals)) if sf_vals else 0.0
        tot_sf_hits = sum(o.matched_supporting_fact_count for o in outcomes)
        density = (
            (float(tot_sf_hits) / float(tot_tokens)) * 1000.0 if tot_tokens > 0 else 0.0
        )
        groundedness = sum(o.answer_groundedness for o in outcomes) / float(n)
        return {
            "accuracy": round(acc, 6),
            "exact_match": round(em, 6),
            "token_f1": round(f1, 6),
            "nli_entailment_accuracy": round(nli_mean, 6),
            "mean_context_tokens": round(mean_tokens, 6),
            "context_supporting_fact_recall": round(sf_recall, 6),
            "signal_to_token_density": round(density, 6),
            "answer_groundedness": round(groundedness, 6),
        }

    async def evaluate_noise_transfer(
        self,
        *,
        clean_kg: ContextRetriever,
        corrupted_kg: ContextRetriever,
        clean_theory_graph: ContextRetriever,
        corrupted_theory_graph: ContextRetriever,
        items: Sequence[GraphQAItem],
    ) -> tuple[list[MetricValue], dict[str, Any]]:
        """Evaluate Corrupted-Edge Noise-Transfer resistance across L2 KG vs. L3 TheoryGraph."""
        clean_kg_out = await self._evaluate_condition("clean_kg", clean_kg, items)
        corr_kg_out = await self._evaluate_condition(
            "corrupted_knowledge_graph", corrupted_kg, items
        )
        clean_tn_out = await self._evaluate_condition(
            "clean_theory_graph", clean_theory_graph, items
        )
        corr_tn_out = await self._evaluate_condition(
            "corrupted_theory_graph", corrupted_theory_graph, items
        )
        return self._score_noise_transfer_outcomes(
            clean_kg_out=clean_kg_out,
            corr_kg_out=corr_kg_out,
            clean_tn_out=clean_tn_out,
            corr_tn_out=corr_tn_out,
        )

    def _score_noise_transfer_outcomes(
        self,
        *,
        clean_kg_out: Sequence[_ItemConditionOutcome],
        corr_kg_out: Sequence[_ItemConditionOutcome],
        clean_tn_out: Sequence[_ItemConditionOutcome],
        corr_tn_out: Sequence[_ItemConditionOutcome],
    ) -> tuple[list[MetricValue], dict[str, Any]]:
        """Compute Noise-Transfer drops and resistance advantage with cluster CIs."""
        # Aggregate per document/query cluster
        kg_by_doc: dict[str, list[float]] = defaultdict(list)
        tn_by_doc: dict[str, list[float]] = defaultdict(list)
        for cl, co in zip(clean_kg_out, corr_kg_out, strict=True):
            cid = cl.item.document_id or cl.item.query_id
            kg_by_doc[cid].append(cl.primary_correct - co.primary_correct)
        for cl, co in zip(clean_tn_out, corr_tn_out, strict=True):
            cid = cl.item.document_id or cl.item.query_id
            tn_by_doc[cid].append(cl.primary_correct - co.primary_correct)

        kg_cluster_stats = [
            (sum(kg_by_doc[cid]), 0.0, len(kg_by_doc[cid])) for cid in sorted(kg_by_doc)
        ]
        tn_cluster_stats = [
            (sum(tn_by_doc[cid]), 0.0, len(tn_by_doc[cid])) for cid in sorted(tn_by_doc)
        ]
        adv_cluster_stats = [
            (sum(kg_by_doc[cid]), sum(tn_by_doc[cid]), len(kg_by_doc[cid]))
            for cid in sorted(kg_by_doc)
        ]
        kg_drop, kg_ci, _, kg_lp = compute_cluster_paired_delta_stats(
            kg_cluster_stats,
            confidence_level=self.confidence_level,
            resamples=self.bootstrap_resamples,
            seed=self.bootstrap_seed,
            low_power_threshold=self.min_cluster_count,
        )
        tn_drop, tn_ci, _, tn_lp = compute_cluster_paired_delta_stats(
            tn_cluster_stats,
            confidence_level=self.confidence_level,
            resamples=self.bootstrap_resamples,
            seed=self.bootstrap_seed,
            low_power_threshold=self.min_cluster_count,
        )
        adv, adv_ci, adv_p, adv_lp = compute_cluster_paired_delta_stats(
            adv_cluster_stats,
            confidence_level=self.confidence_level,
            resamples=self.bootstrap_resamples,
            seed=self.bootstrap_seed,
            low_power_threshold=self.min_cluster_count,
        )
        metrics = [
            make_metric(
                "kg_noise_transfer_drop",
                self.domain,
                kg_drop,
                higher_is_better=False,
                unit="delta",
                ci=kg_ci,
                sample_size=len(kg_cluster_stats),
                low_power=kg_lp,
            ),
            make_metric(
                "theory_graph_noise_transfer_drop",
                self.domain,
                tn_drop,
                higher_is_better=False,
                unit="delta",
                ci=tn_ci,
                sample_size=len(tn_cluster_stats),
                low_power=tn_lp,
            ),
            make_metric(
                "noise_transfer_resistance_advantage",
                self.domain,
                adv,
                higher_is_better=True,
                unit="delta",
                ci=adv_ci,
                sample_size=len(adv_cluster_stats),
                low_power=adv_lp,
            ),
        ]
        meta = {
            "kg_noise_transfer_drop": kg_drop,
            "theory_graph_noise_transfer_drop": tn_drop,
            "noise_transfer_resistance_advantage": adv,
            "noise_transfer_p_value": adv_p,
        }
        return metrics, meta

    async def evaluate(
        self,
        predicted: GraphQARetrieverSet | RunSnapshot | RetrievalView,
        reference: GraphQABenchmarkReference | Sequence[GraphQAItem],
        *,
        alignment: GraphAlignment | None = None,
    ) -> EvaluationSliceResult:
        """Execute 5-condition Graph-QA evaluation and emit lift, :math:`S_{\\text{con}}`, and Triad metrics."""
        ref = self._normalize_reference(reference)
        items = list(ref.items)
        if not items:
            empty_metrics: tuple[MetricValue, ...] = (
                make_metric(
                    "theory_graph_accuracy",
                    self.domain,
                    0.0,
                    sample_size=0,
                    low_power=True,
                ),
                make_metric(
                    "delta_mem",
                    self.domain,
                    0.0,
                    unit="delta",
                    sample_size=0,
                    low_power=True,
                ),
                make_metric(
                    "delta_rag",
                    self.domain,
                    0.0,
                    unit="delta",
                    sample_size=0,
                    low_power=True,
                ),
                make_metric(
                    "delta_l3_l2",
                    self.domain,
                    0.0,
                    unit="delta",
                    sample_size=0,
                    low_power=True,
                ),
            )
            return EvaluationSliceResult(
                evaluator_name=self.name,
                evaluator_fingerprint=evaluator_fp(self),
                domain=self.domain,
                slice_name="graph_qa",
                metrics=empty_metrics,
                alignment_id=alignment.alignment_id if alignment is not None else None,
                notes={
                    "dataset_id": ref.dataset_id,
                    "corpus_regime": ref.corpus_regime,
                },
            )

        retriever_set = await self._resolve_retrievers(predicted, ref)

        reader_fp = stable_fingerprint(_component_fp(self.reader_llm))
        if (
            ref.canonical_closed_book_mask is not None
            and ref.canonical_mask_reader_fingerprint is not None
            and ref.canonical_mask_reader_fingerprint != reader_fp
        ):
            raise ValueError(
                "canonical_mask_reader_fingerprint mismatch: pinned mask belongs to "
                f"'{ref.canonical_mask_reader_fingerprint}', active reader is '{reader_fp}'."
            )

        conditions: dict[str, ContextRetriever] = {
            "closed_book": retriever_set.closed_book,
            "dense_chunk": retriever_set.dense_chunk,
            "knowledge_graph": retriever_set.knowledge_graph,
            "theory_graph": retriever_set.theory_graph,
        }
        if retriever_set.upper_bound is not None:
            conditions["upper_bound"] = retriever_set.upper_bound

        outcomes_by_cond: dict[str, list[_ItemConditionOutcome]] = {}
        for cond_name, cond_ret in conditions.items():
            outcomes_by_cond[cond_name] = await self._evaluate_condition(
                cond_name, cond_ret, items
            )

        metrics: list[MetricValue] = []
        error_buckets: list[EvaluationErrorBucket] = []
        confusion_matrices: list[ConfusionMatrixResult] = []
        faithfulness_matrices: list[ReasoningFaithfulnessMatrix] = []
        paired_deltas_meta: dict[str, Any] = {}
        condition_summaries: dict[str, dict[str, float]] = {}

        num_clusters = len({it.document_id or it.query_id for it in items})
        overall_low_power = num_clusters < self.min_cluster_count

        for cond_name, cond_outcomes in outcomes_by_cond.items():
            summary = self._summarize_condition(cond_outcomes)
            condition_summaries[cond_name] = summary
            metrics.extend(
                [
                    make_metric(
                        f"{cond_name}_accuracy",
                        self.domain,
                        summary["accuracy"],
                        sample_size=num_clusters,
                        low_power=overall_low_power,
                    ),
                    make_metric(
                        f"{cond_name}_exact_match",
                        self.domain,
                        summary["exact_match"],
                        sample_size=len(cond_outcomes),
                        low_power=overall_low_power,
                    ),
                    make_metric(
                        f"{cond_name}_token_f1",
                        self.domain,
                        summary["token_f1"],
                        sample_size=len(cond_outcomes),
                        low_power=overall_low_power,
                    ),
                    make_metric(
                        f"{cond_name}_mean_context_tokens",
                        self.domain,
                        summary["mean_context_tokens"],
                        higher_is_better=False,
                        unit="tokens",
                        sample_size=len(cond_outcomes),
                    ),
                    make_metric(
                        f"{cond_name}_context_supporting_fact_recall",
                        self.domain,
                        summary["context_supporting_fact_recall"],
                        sample_size=len(cond_outcomes),
                    ),
                    make_metric(
                        f"{cond_name}_signal_to_token_density",
                        self.domain,
                        summary["signal_to_token_density"],
                        unit="facts_per_1k_tokens",
                        sample_size=len(cond_outcomes),
                    ),
                    make_metric(
                        f"{cond_name}_answer_groundedness",
                        self.domain,
                        summary["answer_groundedness"],
                        sample_size=len(cond_outcomes),
                    ),
                ]
            )
            if self.nli_verifier is not None:
                metrics.append(
                    make_metric(
                        f"{cond_name}_nli_entailment_accuracy",
                        self.domain,
                        summary["nli_entailment_accuracy"],
                        sample_size=len(cond_outcomes),
                    )
                )

            faith_records = [
                ClassificationRecord(
                    item_id=o.item.query_id,
                    gold_label="correct",
                    pred_label="correct" if o.primary_correct >= 0.5 else "wrong",
                    evidence_grounded=o.trace_grounded,
                )
                for o in cond_outcomes
            ]
            faith_mat = compute_reasoning_faithfulness_matrix(
                f"faithfulness_{cond_name}", faith_records
            )
            faithfulness_matrices.append(faith_mat)
            metrics.extend(
                [
                    make_metric(
                        f"{cond_name}_grounded_accuracy",
                        self.domain,
                        faith_mat.grounded_accuracy,
                        sample_size=len(cond_outcomes),
                    ),
                    make_metric(
                        f"{cond_name}_unfaithful_shortcut_rate",
                        self.domain,
                        faith_mat.unfaithful_shortcut_rate,
                        higher_is_better=False,
                        sample_size=len(cond_outcomes),
                    ),
                ]
            )
            if faith_mat.correct_and_ungrounded > 0:
                error_buckets.append(
                    EvaluationErrorBucket(
                        bucket=f"{cond_name}_ungrounded_memorized_guess",
                        count=faith_mat.correct_and_ungrounded,
                        description=(
                            f"Correct answers under '{cond_name}' whose reasoning trace "
                            "was not grounded in retrieved context."
                        ),
                    )
                )

            verdict_records = [
                ClassificationRecord(
                    item_id=o.item.query_id,
                    gold_label=o.item.expected_conclusion_polarity,
                    pred_label=o.answer.verdict,
                    evidence_grounded=o.trace_grounded,
                )
                for o in cond_outcomes
                if o.item.expected_conclusion_polarity is not None
            ]
            if verdict_records:
                v_cm = compute_confusion_matrix_result(
                    f"verdict_{cond_name}", verdict_records, GRAPH_QA_VERDICTS
                )
                confusion_matrices.append(v_cm)
                metrics.append(
                    make_metric(
                        f"{cond_name}_verdict_mcc",
                        self.domain,
                        v_cm.matthews_corrcoef,
                        sample_size=len(verdict_records),
                    )
                )

        # Causal lift deltas (paired across identical queries and token budget)
        cb_out = outcomes_by_cond["closed_book"]
        dc_out = outcomes_by_cond["dense_chunk"]
        kg_out = outcomes_by_cond["knowledge_graph"]
        tn_out = outcomes_by_cond["theory_graph"]

        for delta_name, cand_o, base_o in (
            ("delta_mem", tn_out, cb_out),
            ("delta_rag", tn_out, dc_out),
            ("delta_l3_l2", tn_out, kg_out),
        ):
            mv, pmd = self._paired_delta(delta_name, cand_o, base_o)
            metrics.append(mv)
            paired_deltas_meta[delta_name] = pmd.model_dump(mode="json")

        # Condition 5 upper-bound decomposition: graph_extraction_loss vs. oracle_passage_gap
        resolved_ub_kind: str | None = None
        if "upper_bound" in outcomes_by_cond:
            ub_out = outcomes_by_cond["upper_bound"]
            ub_acc = condition_summaries["upper_bound"]["accuracy"]
            inferred_kind = (
                ub_out[0].context.metadata.get("upper_bound_kind") if ub_out else None
            )
            if inferred_kind is None and ub_out:
                inferred_kind = (
                    "gold_graph"
                    if ub_out[0].context.retriever_kind == "gold_graph"
                    else "gold_passages"
                )
            resolved_ub_kind = ref.upper_bound_kind or (
                str(inferred_kind) if inferred_kind is not None else "gold_passages"
            )
            gap_metric_name = (
                "graph_extraction_loss"
                if resolved_ub_kind == "gold_graph"
                else "oracle_passage_gap"
            )
            gap_mv, gap_pmd = self._paired_delta(
                gap_metric_name, ub_out, tn_out, higher_is_better=False
            )
            metrics.append(gap_mv)
            paired_deltas_meta[gap_metric_name] = gap_pmd.model_dump(mode="json")
            metrics.append(
                make_metric(
                    "reader_serialization_ceiling",
                    self.domain,
                    max(0.0, 1.0 - ub_acc),
                    higher_is_better=False,
                    sample_size=len(ub_out),
                )
            )

        # Claim-scoped Symbolic-to-Reader Consistency S_con
        (
            s_con,
            s_con_cov,
            s_con_overrides,
            s_con_total,
            s_con_cm,
        ) = await self._compute_s_con(tn_out, alignment=alignment)
        if s_con is not None:
            metrics.extend(
                [
                    make_metric(
                        "s_con",
                        self.domain,
                        s_con,
                        sample_size=s_con_total,
                        low_power=(s_con_total < self.min_cluster_count),
                    ),
                    make_metric(
                        "s_con_coverage",
                        self.domain,
                        s_con_cov,
                        sample_size=s_con_total,
                    ),
                ]
            )
        if s_con_cm is not None:
            confusion_matrices.append(s_con_cm)
        if s_con_overrides > 0:
            error_buckets.append(
                EvaluationErrorBucket(
                    bucket="s_con_override",
                    count=s_con_overrides,
                    description=(
                        "Claim queries where the Reader LLM verdict contradicted "
                        "the discretized D-QBAF tau* verdict."
                    ),
                )
            )

        # Memorization stratification & zero-memorization regime gating
        cb_acc = condition_summaries["closed_book"]["accuracy"]
        is_saturated = cb_acc > self.closed_book_saturation_threshold
        zero_mem_eligible = (
            ref.corpus_regime in {"post_cutoff", "counterfactual"} and not is_saturated
        )
        metrics.extend(
            [
                make_metric(
                    "closed_book_memorization_saturated",
                    self.domain,
                    1.0 if is_saturated else 0.0,
                    higher_is_better=False,
                    threshold=0.0,
                    sample_size=len(items),
                ),
                make_metric(
                    "zero_memorization_claim_eligible",
                    self.domain,
                    1.0 if zero_mem_eligible else 0.0,
                    sample_size=len(items),
                ),
            ]
        )
        if is_saturated:
            error_buckets.append(
                EvaluationErrorBucket(
                    bucket="closed_book_memorization_saturation",
                    count=sum(1 for o in cb_out if o.primary_correct >= 0.5),
                    description=(
                        f"Closed-book accuracy ({cb_acc:.3f}) exceeded saturation "
                        f"threshold ({self.closed_book_saturation_threshold:.2f})."
                    ),
                )
            )

        if ref.canonical_closed_book_mask is not None:
            resolved_mask = {
                it.query_id: bool(
                    ref.canonical_closed_book_mask.get(it.query_id, False)
                )
                for it in items
            }
        else:
            resolved_mask = {
                o.item.query_id: bool(o.primary_correct >= 0.5) for o in cb_out
            }

        unmem_bool_mask = [not resolved_mask[it.query_id] for it in items]
        unmem_count = sum(1 for flag in unmem_bool_mask if flag)
        unmem_clusters = len(
            {
                it.document_id or it.query_id
                for idx, it in enumerate(items)
                if unmem_bool_mask[idx]
            }
        )
        unmem_low_power = unmem_clusters < self.min_cluster_count
        metrics.append(
            make_metric(
                "unmemorized_subset_count",
                self.domain,
                float(unmem_count),
                unit="count",
                sample_size=len(items),
            )
        )
        if unmem_count > 0:
            unmem_tn = [o for idx, o in enumerate(tn_out) if unmem_bool_mask[idx]]
            unmem_dc = [o for idx, o in enumerate(dc_out) if unmem_bool_mask[idx]]
            unmem_cb = [o for idx, o in enumerate(cb_out) if unmem_bool_mask[idx]]
            unmem_kg = [o for idx, o in enumerate(kg_out) if unmem_bool_mask[idx]]
            metrics.extend(
                [
                    make_metric(
                        "unmemorized_theory_graph_accuracy",
                        self.domain,
                        sum(o.primary_correct for o in unmem_tn) / float(unmem_count),
                        sample_size=unmem_clusters,
                        low_power=unmem_low_power,
                    ),
                    make_metric(
                        "unmemorized_dense_chunk_accuracy",
                        self.domain,
                        sum(o.primary_correct for o in unmem_dc) / float(unmem_count),
                        sample_size=unmem_clusters,
                        low_power=unmem_low_power,
                    ),
                    make_metric(
                        "unmemorized_knowledge_graph_accuracy",
                        self.domain,
                        sum(o.primary_correct for o in unmem_kg) / float(unmem_count),
                        sample_size=unmem_clusters,
                        low_power=unmem_low_power,
                    ),
                    make_metric(
                        "unmemorized_closed_book_accuracy",
                        self.domain,
                        sum(o.primary_correct for o in unmem_cb) / float(unmem_count),
                        sample_size=unmem_clusters,
                        low_power=unmem_low_power,
                    ),
                ]
            )
            for name_suffix, cand_o, base_o in (
                ("unmemorized_delta_mem", tn_out, cb_out),
                ("unmemorized_delta_rag", tn_out, dc_out),
                ("unmemorized_delta_l3_l2", tn_out, kg_out),
            ):
                u_mv, u_pmd = self._paired_delta(
                    name_suffix, cand_o, base_o, subset_mask=unmem_bool_mask
                )
                metrics.append(u_mv)
                paired_deltas_meta[name_suffix] = u_pmd.model_dump(mode="json")

        # Phase A Diagnostic Slices: Dialectical Conflict, Multi-Hop, Suppositional
        slice_breakdowns: dict[str, dict[str, Any]] = {}
        conflict_mask = ["dialectical_conflict" in it.slice_tags for it in items]
        if any(conflict_mask):
            c_tn = [o for idx, o in enumerate(tn_out) if conflict_mask[idx]]
            c_dc = [o for idx, o in enumerate(dc_out) if conflict_mask[idx]]
            c_tn_acc = sum(o.primary_correct for o in c_tn) / float(len(c_tn))
            c_dc_acc = sum(o.primary_correct for o in c_dc) / float(len(c_dc))
            c_mv, c_pmd = self._paired_delta(
                "dialectical_conflict_delta_rag",
                tn_out,
                dc_out,
                subset_mask=conflict_mask,
            )
            c_s_con, _, _, _, _ = await self._compute_s_con(c_tn, alignment=alignment)
            metrics.extend(
                [
                    make_metric(
                        "dialectical_conflict_theory_graph_accuracy",
                        self.domain,
                        c_tn_acc,
                        sample_size=len(c_tn),
                        low_power=(len(c_tn) < self.min_cluster_count),
                    ),
                    make_metric(
                        "dialectical_conflict_dense_chunk_accuracy",
                        self.domain,
                        c_dc_acc,
                        sample_size=len(c_dc),
                        low_power=(len(c_dc) < self.min_cluster_count),
                    ),
                    c_mv,
                ]
            )
            if c_s_con is not None:
                metrics.append(
                    make_metric(
                        "dialectical_conflict_s_con",
                        self.domain,
                        c_s_con,
                        sample_size=len(c_tn),
                    )
                )
            paired_deltas_meta["dialectical_conflict_delta_rag"] = c_pmd.model_dump(
                mode="json"
            )
            slice_breakdowns["dialectical_conflict"] = {
                "count": len(c_tn),
                "theory_graph_accuracy": round(c_tn_acc, 6),
                "dense_chunk_accuracy": round(c_dc_acc, 6),
                "delta_rag": c_mv.value,
                "s_con": c_s_con,
            }

        for tag_name, predicate in (
            (
                "multi_hop",
                lambda it: it.reasoning_hop_count >= 2 or "multi_hop" in it.slice_tags,
            ),
            ("suppositional", lambda it: "suppositional" in it.slice_tags),
        ):
            tag_mask = [predicate(it) for it in items]
            if any(tag_mask):
                t_tn = [o for idx, o in enumerate(tn_out) if tag_mask[idx]]
                t_dc = [o for idx, o in enumerate(dc_out) if tag_mask[idx]]
                t_kg = [o for idx, o in enumerate(kg_out) if tag_mask[idx]]
                slice_breakdowns[tag_name] = {
                    "count": len(t_tn),
                    "theory_graph_accuracy": round(
                        sum(o.primary_correct for o in t_tn) / float(len(t_tn)), 6
                    ),
                    "dense_chunk_accuracy": round(
                        sum(o.primary_correct for o in t_dc) / float(len(t_dc)), 6
                    ),
                    "knowledge_graph_accuracy": round(
                        sum(o.primary_correct for o in t_kg) / float(len(t_kg)), 6
                    ),
                }

        # Corrupted-Edge Noise-Transfer Slice (Phase A)
        noise_meta: dict[str, Any] = {}
        if (
            retriever_set.corrupted_knowledge_graph is not None
            and retriever_set.corrupted_theory_graph is not None
        ):
            corr_kg_out = await self._evaluate_condition(
                "corrupted_knowledge_graph",
                retriever_set.corrupted_knowledge_graph,
                items,
            )
            corr_tn_out = await self._evaluate_condition(
                "corrupted_theory_graph",
                retriever_set.corrupted_theory_graph,
                items,
            )
            noise_metrics, noise_meta = self._score_noise_transfer_outcomes(
                clean_kg_out=kg_out,
                corr_kg_out=corr_kg_out,
                clean_tn_out=tn_out,
                corr_tn_out=corr_tn_out,
            )
            metrics.extend(noise_metrics)

        notes: dict[str, str] = {
            "dataset_id": ref.dataset_id,
            "corpus_regime": ref.corpus_regime,
            "reader_model_fingerprint": reader_fp,
        }
        if resolved_ub_kind is not None:
            notes["upper_bound_kind"] = resolved_ub_kind
        if overall_low_power:
            p_min = 2.0 ** (1 - max(1, num_clusters))
            notes["low_power_note"] = (
                f"Cluster sample size N={num_clusters} < {self.min_cluster_count}: "
                f"BCa disabled; exact permutation floor p_min=2^(1-N)={p_min:.6g}."
            )

        return EvaluationSliceResult(
            evaluator_name=self.name,
            evaluator_fingerprint=evaluator_fp(self),
            domain=self.domain,
            slice_name="graph_qa",
            metrics=tuple(metrics),
            error_buckets=tuple(error_buckets),
            confusion_matrices=tuple(confusion_matrices),
            faithfulness_matrices=tuple(faithfulness_matrices),
            alignment_id=alignment.alignment_id if alignment is not None else None,
            notes=notes,
            metadata={
                "max_tokens": self.max_tokens,
                "num_queries": len(items),
                "num_clusters": num_clusters,
                "low_power": overall_low_power,
                "condition_summaries": condition_summaries,
                "paired_deltas": paired_deltas_meta,
                "canonical_closed_book_mask": resolved_mask,
                "canonical_mask_reader_fingerprint": reader_fp,
                "upper_bound_kind": resolved_ub_kind,
                "slice_breakdowns": slice_breakdowns,
                "noise_transfer": noise_meta,
            },
        )


__all__ = [
    "GRAPH_QA_READER_PROMPT",
    "GraphQAReasoningEvaluator",
    "compute_cluster_paired_delta_stats",
    "compute_qa_exact_match",
    "compute_qa_token_f1",
    "discretize_tau_star",
]
