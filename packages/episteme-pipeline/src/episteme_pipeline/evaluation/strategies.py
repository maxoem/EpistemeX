"""Evaluation strategies and registry for pluggable, dataset-agnostic evaluation.

Provides the sovereign `EvaluationStrategy` protocol, standard concrete strategies
(structuralist theory-nets, L2 information extraction, L3 argumentation), and a
`StrategyRegistry` allowing automatic inference or user-injected evaluation routines.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import epistemetrics as em
import networkx as nx
from episteme_contracts.domain import (
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from episteme_contracts.schema import SchemaConfig

from episteme_pipeline.artifacts.execution import (
    ArtifactCollection,
    Phase2ArtifactsView,
    Phase3ArtifactsView,
    Phase4ArtifactsView,
)
from episteme_pipeline.evaluation.benchmarks.arg_microtexts import (
    load_arg_microtexts_subset,
)
from episteme_pipeline.evaluation.benchmarks.scierc import load_scierc_subset
from episteme_pipeline.evaluation.benchmarks.structuralist import (
    load_structuralist_benchmark,
)
from episteme_pipeline.evaluation.models import (
    DatasetType,
    EvaluationLevel,
    EvaluationMetric,
    EvaluationOutcome,
    EvaluationResult,
)
from episteme_pipeline.evaluation.scorers.domain_bridge import (
    l2_triples_to_digraph,
)
from episteme_pipeline.evaluation.scorers.model_scorer import ModelScorer
from episteme_pipeline.evaluation.scorers.oep import OptimalEditPathEvaluator

logger = logging.getLogger(__name__)


@runtime_checkable
class EvaluationStrategy(Protocol):
    """Protocol defining a sovereign evaluation strategy contract."""

    async def evaluate(
        self,
        predicted: Any,
        gold: Any,
        run_id: str,
        context: dict[str, Any] | None = None,
    ) -> list[EvaluationResult]:
        """Evaluate predicted pipeline representations against gold standard benchmarks.

        Parameters
        ----------
        predicted : Any
            Predicted pipeline output representation.
        gold : Any
            Gold standard reference representation or path.
        run_id : str
            Run identifier for tracking and telemetry.
        context : dict of str to Any, optional
            Additional contextual configuration (thresholds, corpus paths, metadata).

        Returns
        -------
        list of EvaluationResult
            List of evaluated results across stage or component levels.
        """
        ...


class StructuralistStrategy:
    """Strategy for evaluating formal Bourbaki structuralist TheoryNets and theory dynamics.

    Evaluates model component completeness (MCC), property fidelity score (PFS),
    axiom omission rate (AOR), and specialization poset hierarchies.
    """

    def __init__(self, model_scorer: ModelScorer | None = None) -> None:
        """Initialize the structuralist evaluation strategy.

        Parameters
        ----------
        model_scorer : ModelScorer, optional
            Underlying Bourbaki model component scorer. If None, instantiates a default.
        """
        self.model_scorer = model_scorer or ModelScorer()

    async def evaluate(
        self,
        predicted: Any,
        gold: Any,
        run_id: str,
        context: dict[str, Any] | None = None,
    ) -> list[EvaluationResult]:
        """Evaluate structuralist theory components and optional poset hierarchies.

        Parameters
        ----------
        predicted : Any
            Predicted TheoryNet, ArtifactCollection, or TheoryGraph.
        gold : Any
            Path to STNB JSON-LD file, TheoryGraph, or NetworkX DiGraph.
        run_id : str
            Run identifier.
        context : dict of str to Any, optional
            Evaluation hyperparameters such as min_mcc, min_pfs, dataset_ref.

        Returns
        -------
        list of EvaluationResult
            Structuralist evaluation results.
        """
        ctx = context or {}
        dataset_ref = ctx.get("dataset_ref")
        gold_target = gold

        if isinstance(gold, (str, Path)) and Path(gold).is_file():
            if not dataset_ref:
                dataset_ref = str(gold)
            _, gold_target = load_structuralist_benchmark(gold)

        min_mcc = ctx.get("min_mcc", self.model_scorer.min_mcc)
        min_pfs = ctx.get("min_pfs", self.model_scorer.min_pfs)
        sim_threshold = ctx.get("sim_threshold", self.model_scorer.sim_threshold)

        scorer = ModelScorer(
            min_mcc=min_mcc, min_pfs=min_pfs, sim_threshold=sim_threshold
        )
        stage_res = scorer.evaluate_to_result(
            predicted=predicted,
            gold=gold_target,
            run_id=run_id,
            phase_name=ctx.get("phase_name", "Phase 6: TheoryNet Projection"),
            dataset_ref=dataset_ref
            or (str(gold) if isinstance(gold, (str, Path)) else "in_memory_gold"),
        )
        return [stage_res]

    def build_pipeline(
        self,
        event_emitter: Any | None = None,
        in_memory: bool = True,
        **kwargs: Any,
    ) -> Any:
        """Construct the matching evaluation pipeline for structuralist Bourbaki theory nets.

        Parameters
        ----------
        event_emitter : Any, optional
            Telemetry event bus.
        in_memory : bool, optional
            Whether to run purely in memory without Neo4j (default: True).
        **kwargs : Any
            Additional pipeline construction arguments.

        Returns
        -------
        Pipeline
            Instantiated evaluation pipeline.
        """
        from episteme_pipeline.evaluation.pipelines import (
            build_l4_theorynet_eval_pipeline,
        )

        return build_l4_theorynet_eval_pipeline(
            event_emitter=event_emitter, in_memory=in_memory, **kwargs
        )


class ExtractionStrategy:
    """Strategy for evaluating Layer 2 Named Entity Recognition and Relation Extraction.

    Evaluates exact and token-level entity discovery (F1, Precision, Recall)
    and relation extraction triples, as well as Optimal Edit Path (OEP) error rates.
    """

    def __init__(
        self,
        match_case_sensitive: bool = False,
        schema: SchemaConfig | None = None,
    ) -> None:
        """Initialize the extraction evaluation strategy.

        Parameters
        ----------
        match_case_sensitive : bool, optional
            Whether entity and relation string matching should be case-sensitive (default: False).
        schema : SchemaConfig, optional
            Schema defining taxonomy and relation polarities.
        """
        self.match_case_sensitive = match_case_sensitive
        self.schema = schema

    async def evaluate(
        self,
        predicted: Any,
        gold: Any,
        run_id: str,
        context: dict[str, Any] | None = None,
    ) -> list[EvaluationResult]:
        """Evaluate extracted entities and relation triples against gold annotations.

        Parameters
        ----------
        predicted : Any
            Predicted representation (ArtifactCollection, list of L2Triple/Entity, or DiGraph).
        gold : Any
            Gold standard representation (path to SciERC json, dict with l2_entities/triples, or DiGraph).
        run_id : str
            Run identifier.
        context : dict of str to Any, optional
            Additional contextual configuration.

        Returns
        -------
        list of EvaluationResult
            Entity and relation extraction evaluation results.
        """
        ctx = context or {}
        dataset_ref = ctx.get("dataset_ref")

        # 1. Extract predicted entities and triples
        pred_entities: list[L2Entity] = []
        pred_triples: list[L2Triple] = []

        if isinstance(predicted, ArtifactCollection):
            p2 = Phase2ArtifactsView.from_collection(predicted)
            pred_entities = p2.entities
            pred_triples = list(p2.local_triples)
            p3 = Phase3ArtifactsView.from_collection(predicted)
            pred_triples.extend(p3.global_triples)
        elif isinstance(predicted, list):
            for item in predicted:
                if isinstance(item, L2Entity):
                    pred_entities.append(item)
                elif isinstance(item, L2Triple):
                    pred_triples.append(item)
        elif isinstance(predicted, nx.DiGraph):
            for nid, data in predicted.nodes(data=True):
                pred_entities.append(
                    L2Entity(
                        id=str(nid),
                        name=str(data.get("name", nid)),
                        label=str(data.get("label", data.get("node_type", "Entity"))),
                    )
                )
            for u, v, edata in predicted.edges(data=True):
                pred_triples.append(
                    L2Triple(
                        subject_id=str(u),
                        predicate=str(
                            edata.get("label", edata.get("relation", "related_to"))
                        ),
                        object_id=str(v),
                        confidence=float(edata.get("confidence", 1.0)),
                        scope=str(edata.get("scope", "local")),
                    )
                )

        # 2. Extract gold entities and triples
        gold_entities: list[L2Entity] = []
        gold_triples: list[L2Triple] = []

        if isinstance(gold, (str, Path)) and Path(gold).is_file():
            if not dataset_ref:
                dataset_ref = str(gold)
            gold_data = load_scierc_subset(gold, limit=ctx.get("limit", 1000))
            gold_entities = gold_data.get("l2_entities", [])
            gold_triples = gold_data.get("l2_triples", [])
        elif isinstance(gold, dict):
            gold_entities = gold.get("l2_entities", [])
            gold_triples = gold.get("l2_triples", [])
        elif isinstance(gold, list):
            for item in gold:
                if isinstance(item, L2Entity):
                    gold_entities.append(item)
                elif isinstance(item, L2Triple):
                    gold_triples.append(item)
        elif isinstance(gold, nx.DiGraph):
            for nid, data in gold.nodes(data=True):
                gold_entities.append(
                    L2Entity(
                        id=str(nid),
                        name=str(data.get("name", nid)),
                        label=str(data.get("label", data.get("node_type", "Entity"))),
                    )
                )
            for u, v, edata in gold.edges(data=True):
                gold_triples.append(
                    L2Triple(
                        subject_id=str(u),
                        predicate=str(
                            edata.get("label", edata.get("relation", "related_to"))
                        ),
                        object_id=str(v),
                        confidence=float(edata.get("confidence", 1.0)),
                        scope=str(edata.get("scope", "local")),
                    )
                )

        # 3. Compute Entity Extraction Metrics
        norm = (
            (lambda s: s.strip())
            if self.match_case_sensitive
            else (lambda s: s.strip().lower())
        )
        pred_ent_names = {norm(e.name) for e in pred_entities if e.name}
        gold_ent_names = {norm(e.name) for e in gold_entities if e.name}

        tp_ent = len(pred_ent_names & gold_ent_names)
        len(pred_ent_names - gold_ent_names)
        len(gold_ent_names - pred_ent_names)

        ent_prec = (
            tp_ent / len(pred_ent_names)
            if pred_ent_names
            else (1.0 if not gold_ent_names else 0.0)
        )
        ent_rec = tp_ent / len(gold_ent_names) if gold_ent_names else 1.0
        ent_f1 = (
            (2 * ent_prec * ent_rec) / (ent_prec + ent_rec)
            if (ent_prec + ent_rec) > 0
            else 0.0
        )

        # 4. Compute Relation Extraction Metrics
        pred_ent_id_to_name = {e.id: norm(e.name or e.id) for e in pred_entities}
        gold_ent_id_to_name = {e.id: norm(e.name or e.id) for e in gold_entities}

        pred_rel_tuples = {
            (
                pred_ent_id_to_name.get(t.subject_id, norm(t.subject_id)),
                norm(t.predicate),
                pred_ent_id_to_name.get(t.object_id, norm(t.object_id)),
            )
            for t in pred_triples
        }
        gold_rel_tuples = {
            (
                gold_ent_id_to_name.get(t.subject_id, norm(t.subject_id)),
                norm(t.predicate),
                gold_ent_id_to_name.get(t.object_id, norm(t.object_id)),
            )
            for t in gold_triples
        }

        tp_rel = len(pred_rel_tuples & gold_rel_tuples)
        rel_prec = (
            tp_rel / len(pred_rel_tuples)
            if pred_rel_tuples
            else (1.0 if not gold_rel_tuples else 0.0)
        )
        rel_rec = tp_rel / len(gold_rel_tuples) if gold_rel_tuples else 1.0
        rel_f1 = (
            (2 * rel_prec * rel_rec) / (rel_prec + rel_rec)
            if (rel_prec + rel_rec) > 0
            else 0.0
        )

        # 5. Compute Graph Edit Rates (OEP)
        pred_graph = l2_triples_to_digraph(pred_entities, pred_triples)
        gold_graph = l2_triples_to_digraph(gold_entities, gold_triples)

        matched_preds = []
        matched_golds = []
        for u, v, data in pred_graph.edges(data=True):
            lbl = norm(str(data.get("label", "")))
            gold_e = (u, v)
            if gold_graph.has_edge(u, v):
                g_lbl = norm(str(gold_graph.edges[u, v].get("label", "")))
                if lbl == g_lbl:
                    matched_preds.append((u, v))
                    matched_golds.append(gold_e)

        hallucination_rate, omission_rate = OptimalEditPathEvaluator.compute_rates(
            pred_graph, gold_graph, matched_preds, matched_golds
        )

        # 6. Compute Polarity Concordance
        schema = ctx.get("schema") or self.schema
        polarity_accuracy = 1.0
        polarity_conflict_rate = 0.0
        if schema and schema.relation_polarities:
            pred_pair_pols: dict[tuple[str, str], set[int]] = {}
            for t in pred_triples:
                pair = (
                    pred_ent_id_to_name.get(t.subject_id, norm(t.subject_id)),
                    pred_ent_id_to_name.get(t.object_id, norm(t.object_id)),
                )
                pol = schema.relation_polarities.get(
                    t.predicate, schema.relation_polarities.get(t.predicate.upper(), 0)
                )
                pred_pair_pols.setdefault(pair, set()).add(pol)

            gold_pair_pols: dict[tuple[str, str], set[int]] = {}
            for t in gold_triples:
                pair = (
                    gold_ent_id_to_name.get(t.subject_id, norm(t.subject_id)),
                    gold_ent_id_to_name.get(t.object_id, norm(t.object_id)),
                )
                pol = schema.relation_polarities.get(
                    t.predicate, schema.relation_polarities.get(t.predicate.upper(), 0)
                )
                gold_pair_pols.setdefault(pair, set()).add(pol)

            shared_pairs = set(pred_pair_pols.keys()) & set(gold_pair_pols.keys())
            if shared_pairs:
                correct_pols = sum(
                    1
                    for pair in shared_pairs
                    if pred_pair_pols[pair] & gold_pair_pols[pair]
                )
                conflicts = sum(
                    1
                    for pair in shared_pairs
                    if any(
                        (pp > 0 and gp < 0) or (pp < 0 and gp > 0)
                        for pp in pred_pair_pols[pair]
                        for gp in gold_pair_pols[pair]
                    )
                )
                polarity_accuracy = round(correct_pols / len(shared_pairs), 4)
                polarity_conflict_rate = round(conflicts / len(shared_pairs), 4)

        outcome = (
            EvaluationOutcome.PASS
            if (ent_f1 >= 0.5 and rel_f1 >= 0.4 and polarity_conflict_rate <= 0.1)
            else EvaluationOutcome.WARNING
            if (ent_f1 > 0 or rel_f1 > 0)
            else EvaluationOutcome.FAIL
        )

        metrics = [
            EvaluationMetric(name="entity_precision", value=ent_prec),
            EvaluationMetric(name="entity_recall", value=ent_rec),
            EvaluationMetric(name="entity_f1", value=ent_f1),
            EvaluationMetric(name="relation_precision", value=rel_prec),
            EvaluationMetric(name="relation_recall", value=rel_rec),
            EvaluationMetric(name="relation_f1", value=rel_f1),
            EvaluationMetric(name="hallucination_rate", value=hallucination_rate),
            EvaluationMetric(name="omission_rate", value=omission_rate),
            EvaluationMetric(name="polarity_accuracy", value=polarity_accuracy),
            EvaluationMetric(
                name="polarity_conflict_rate", value=polarity_conflict_rate
            ),
        ]

        markdown_report = (
            "## Layer 2 Information Extraction Evaluation Report\n\n"
            f"- **Entity F1:** {ent_f1:.4f} (P: {ent_prec:.4f}, R: {ent_rec:.4f})\n"
            f"- **Relation F1:** {rel_f1:.4f} (P: {rel_prec:.4f}, R: {rel_rec:.4f})\n"
            f"- **Hallucination Rate:** {hallucination_rate:.4f}\n"
            f"- **Omission Rate:** {omission_rate:.4f}\n"
            f"- **Predicted Entities/Triples:** {len(pred_entities)} / {len(pred_triples)}\n"
            f"- **Gold Entities/Triples:** {len(gold_entities)} / {len(gold_triples)}\n"
        )

        result = EvaluationResult(
            run_id=run_id,
            evaluation_level=EvaluationLevel.STAGE,
            phase_name=ctx.get("phase_name", "Phase 2 & 3: Information Extraction"),
            dataset_ref=dataset_ref or "in_memory_extraction",
            dataset_type=DatasetType.GOLD,
            metrics=metrics,
            outcome=outcome,
            notes={
                "category": "information_extraction",
                "markdown_report": markdown_report,
            },
        )
        return [result]

    def build_pipeline(
        self,
        event_emitter: Any | None = None,
        in_memory: bool = True,
        **kwargs: Any,
    ) -> Any:
        """Construct the matching evaluation pipeline for Layer 2 extraction.

        Parameters
        ----------
        event_emitter : Any, optional
            Telemetry event bus.
        in_memory : bool, optional
            Whether to run purely in memory without Neo4j (default: True).
        **kwargs : Any
            Additional pipeline construction arguments.

        Returns
        -------
        Pipeline
            Instantiated evaluation pipeline.
        """
        from episteme_pipeline.evaluation.pipelines import build_l2_eval_pipeline

        return build_l2_eval_pipeline(
            event_emitter=event_emitter, in_memory=in_memory, **kwargs
        )


class ArgumentationStrategy:
    """Strategy for evaluating Layer 3 Argument Component (ADU) and Relation (ARC) Mining."""

    def __init__(self, schema: SchemaConfig | None = None) -> None:
        """Initialize the argumentation evaluation strategy.

        Parameters
        ----------
        schema : SchemaConfig, optional
            Schema defining argument taxonomy and relation polarities.
        """
        self.schema = schema

    async def evaluate(
        self,
        predicted: Any,
        gold: Any,
        run_id: str,
        context: dict[str, Any] | None = None,
    ) -> list[EvaluationResult]:
        """Evaluate argument component identification and stance relation extraction.

        Parameters
        ----------
        predicted : Any
            Predicted representation containing TheoryAtom and TheoryRelation objects.
        gold : Any
            Gold standard benchmark representation (path or dictionary).
        run_id : str
            Run identifier.
        context : dict of str to Any, optional
            Additional contextual configuration.

        Returns
        -------
        list of EvaluationResult
            Argumentation evaluation results.
        """
        ctx = context or {}
        dataset_ref = ctx.get("dataset_ref")

        pred_atoms: list[TheoryAtom] = []
        pred_relations: list[TheoryRelation] = []

        if isinstance(predicted, ArtifactCollection):
            p4 = Phase4ArtifactsView.from_collection(predicted)
            pred_atoms = p4.theory_atoms
            pred_relations = p4.theory_relations
        elif isinstance(predicted, TheoryNet):
            pred_atoms = list(predicted.atoms)
            pred_relations = list(predicted.relations)
        elif isinstance(predicted, list):
            for item in predicted:
                if isinstance(item, TheoryAtom):
                    pred_atoms.append(item)
                elif isinstance(item, TheoryRelation):
                    pred_relations.append(item)

        gold_atoms: list[TheoryAtom] = []
        gold_relations: list[TheoryRelation] = []

        if isinstance(gold, (str, Path)) and Path(gold).is_file():
            if not dataset_ref:
                dataset_ref = str(gold)
            gold_data = load_arg_microtexts_subset(gold, limit=ctx.get("limit", 1000))
            gold_atoms = gold_data.get("l3_atoms", [])
            gold_relations = gold_data.get("l3_relations", [])
        elif isinstance(gold, TheoryNet):
            gold_atoms = list(gold.atoms)
            gold_relations = list(gold.relations)
        elif isinstance(gold, dict):
            gold_atoms = gold.get("l3_atoms", [])
            gold_relations = gold.get("l3_relations", [])

        pred_texts = {a.text.strip().lower() for a in pred_atoms if a.text}
        gold_texts = {a.text.strip().lower() for a in gold_atoms if a.text}

        tp_adu = len(pred_texts & gold_texts)
        prec_adu = (
            tp_adu / len(pred_texts) if pred_texts else (1.0 if not gold_texts else 0.0)
        )
        rec_adu = tp_adu / len(gold_texts) if gold_texts else 1.0
        f1_adu = (
            (2 * prec_adu * rec_adu) / (prec_adu + rec_adu)
            if (prec_adu + rec_adu) > 0
            else 0.0
        )

        pred_atom_id_to_text = {
            a.id: a.text.strip().lower() for a in pred_atoms if a.text
        }
        gold_atom_id_to_text = {
            a.id: a.text.strip().lower() for a in gold_atoms if a.text
        }

        pred_rels = {
            (
                pred_atom_id_to_text.get(r.source_id, r.source_id.lower()),
                r.relation_type.lower().strip(),
                pred_atom_id_to_text.get(r.target_id, r.target_id.lower()),
            )
            for r in pred_relations
        }
        gold_rels = {
            (
                gold_atom_id_to_text.get(r.source_id, r.source_id.lower()),
                r.relation_type.lower().strip(),
                gold_atom_id_to_text.get(r.target_id, r.target_id.lower()),
            )
            for r in gold_relations
        }

        tp_rel = len(pred_rels & gold_rels)
        prec_rel = (
            tp_rel / len(pred_rels) if pred_rels else (1.0 if not gold_rels else 0.0)
        )
        rec_rel = tp_rel / len(gold_rels) if gold_rels else 1.0
        f1_rel = (
            (2 * prec_rel * rec_rel) / (prec_rel + rec_rel)
            if (prec_rel + rec_rel) > 0
            else 0.0
        )

        # Compute Polarity Concordance
        schema = ctx.get("schema") or self.schema
        polarity_accuracy = 1.0
        polarity_conflict_rate = 0.0
        if schema and schema.relation_polarities:
            pred_pair_pols: dict[tuple[str, str], set[int]] = {}
            for r in pred_relations:
                src = pred_atom_id_to_text.get(r.source_id, r.source_id.lower())
                tgt = pred_atom_id_to_text.get(r.target_id, r.target_id.lower())
                p = schema.relation_polarities.get(
                    r.relation_type,
                    schema.relation_polarities.get(r.relation_type.upper(), 0),
                )
                pred_pair_pols.setdefault((src, tgt), set()).add(p)

            gold_pair_pols: dict[tuple[str, str], set[int]] = {}
            for r in gold_relations:
                src = gold_atom_id_to_text.get(r.source_id, r.source_id.lower())
                tgt = gold_atom_id_to_text.get(r.target_id, r.target_id.lower())
                p = schema.relation_polarities.get(
                    r.relation_type,
                    schema.relation_polarities.get(r.relation_type.upper(), 0),
                )
                gold_pair_pols.setdefault((src, tgt), set()).add(p)

            shared_pairs = set(pred_pair_pols.keys()) & set(gold_pair_pols.keys())
            if shared_pairs:
                correct_pols = sum(
                    1
                    for pair in shared_pairs
                    if pred_pair_pols[pair] & gold_pair_pols[pair]
                )
                conflicts = sum(
                    1
                    for pair in shared_pairs
                    if any(
                        (pp > 0 and gp < 0) or (pp < 0 and gp > 0)
                        for pp in pred_pair_pols[pair]
                        for gp in gold_pair_pols[pair]
                    )
                )
                polarity_accuracy = round(correct_pols / len(shared_pairs), 4)
                polarity_conflict_rate = round(conflicts / len(shared_pairs), 4)

        from episteme_pipeline.evaluation.scorers.calibration import CalibrationScorer

        cal_scorer = CalibrationScorer()
        cal_res = cal_scorer.evaluate(pred_relations, gold_relations)

        metrics = [
            EvaluationMetric(name="adu_precision", value=prec_adu),
            EvaluationMetric(name="adu_recall", value=rec_adu),
            EvaluationMetric(name="adu_f1", value=f1_adu),
            EvaluationMetric(name="arc_precision", value=prec_rel),
            EvaluationMetric(name="arc_recall", value=rec_rel),
            EvaluationMetric(name="arc_f1", value=f1_rel),
            EvaluationMetric(name="polarity_accuracy", value=polarity_accuracy),
            EvaluationMetric(
                name="polarity_conflict_rate", value=polarity_conflict_rate
            ),
            EvaluationMetric(name="ece", value=round(cal_res.ece, 4), unit="ratio"),
            EvaluationMetric(
                name="brier_score", value=round(cal_res.brier_score, 4), unit="score"
            ),
            EvaluationMetric(name="mce", value=round(cal_res.mce, 4), unit="ratio"),
        ]

        markdown_report = (
            "## Layer 3 Argumentation Evaluation Report\n\n"
            f"- **ADU Component F1:** {f1_adu:.4f} (P: {prec_adu:.4f}, R: {rec_adu:.4f})\n"
            f"- **ARC Relation F1:** {f1_rel:.4f} (P: {prec_rel:.4f}, R: {rec_rel:.4f})\n"
            f"- **ECE (Expected Calibration Error):** {cal_res.ece:.4f}\n"
            f"- **Brier Score:** {cal_res.brier_score:.4f}\n"
            f"- **Predicted Components/Relations:** {len(pred_atoms)} / {len(pred_relations)}\n"
            f"- **Gold Components/Relations:** {len(gold_atoms)} / {len(gold_relations)}\n"
        )

        diagram_dicts = [b.model_dump() for b in cal_res.bins] if cal_res.bins else None

        result = EvaluationResult(
            run_id=run_id,
            evaluation_level=EvaluationLevel.STAGE,
            phase_name=ctx.get("phase_name", "Phase 4: Argument Mining"),
            dataset_ref=dataset_ref or "in_memory_argumentation",
            dataset_type=DatasetType.GOLD,
            metrics=metrics,
            outcome=EvaluationOutcome.PASS
            if f1_adu >= 0.5
            else EvaluationOutcome.WARNING,
            notes={
                "category": "argumentation_mining",
                "markdown_report": markdown_report,
            },
            reliability_diagram=diagram_dicts,
        )
        return [result]

    def build_pipeline(
        self,
        event_emitter: Any | None = None,
        in_memory: bool = True,
        **kwargs: Any,
    ) -> Any:
        """Construct the matching evaluation pipeline for Layer 3 argumentation.

        Parameters
        ----------
        event_emitter : Any, optional
            Telemetry event bus.
        in_memory : bool, optional
            Whether to run purely in memory without Neo4j (default: True).
        **kwargs : Any
            Additional pipeline construction arguments.

        Returns
        -------
        Pipeline
            Instantiated evaluation pipeline.
        """
        from episteme_pipeline.evaluation.pipelines import build_l3_eval_pipeline

        return build_l3_eval_pipeline(
            event_emitter=event_emitter, in_memory=in_memory, **kwargs
        )


def apply_typo_noise(text: str, typo_rate: float = 0.05, seed: int = 42) -> str:
    """Introduce adversarial character-level typographical mutations into source text.

    Parameters
    ----------
    text : str
        Source input text.
    typo_rate : float, default 0.05
        Probability of introducing a character swap or omission per word.
    seed : int, default 42
        Deterministic random seed.

    Returns
    -------
    str
        Perturbed text with simulated typographical errors.
    """
    if not text or typo_rate <= 0.0:
        return text

    import random

    rng = random.Random(seed)
    words = text.split(" ")
    perturbed_words = []

    for word in words:
        if len(word) > 3 and rng.random() < typo_rate:
            chars = list(word)
            idx = rng.randint(1, len(chars) - 2)
            op = rng.choice(["swap", "drop", "sub"])
            if op == "swap":
                chars[idx], chars[idx + 1] = chars[idx + 1], chars[idx]
            elif op == "drop":
                chars.pop(idx)
            else:
                chars[idx] = rng.choice("abcdefghijklmnopqrstuvwxyz")
            perturbed_words.append("".join(chars))
        else:
            perturbed_words.append(word)

    return " ".join(perturbed_words)


def apply_sentence_shuffling(text: str, seed: int = 42) -> str:
    """Perturb discourse structure by permuting sentence order.

    Parameters
    ----------
    text : str
        Source paragraph or multi-sentence chunk text.
    seed : int, default 42
        Deterministic random seed.

    Returns
    -------
    str
        Perturbed text with shuffled sentences.
    """
    if not text:
        return text

    import random
    import re

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if len(sentences) <= 1:
        return text

    rng = random.Random(seed)
    shuffled = list(sentences)
    rng.shuffle(shuffled)
    return " ".join(shuffled)


def apply_entity_synonym_swaps(
    text: str,
    synonyms: dict[str, str] | None = None,
    seed: int = 42,
) -> str:
    """Replace entity names and key terms with lexical synonyms or paraphrase variants.

    Parameters
    ----------
    text : str
        Source text snippet.
    synonyms : dict of str to str, optional
        Mapping from canonical entity names to synonym variants.
    seed : int, default 42
        Deterministic random seed.

    Returns
    -------
    str
        Text with synonym replacements applied.
    """
    if not text or not synonyms:
        return text

    import re

    result = text
    for canon, syn in synonyms.items():
        pattern = re.compile(rf"\b{re.escape(canon)}\b", flags=re.IGNORECASE)
        result = pattern.sub(syn, result)
    return result


def apply_graph_perturbation(
    graph: nx.DiGraph,
    drop_rate: float = 0.10,
    seed: int = 42,
) -> nx.DiGraph:
    """Introduce stochastic relational noise by dropping a fraction of graph edges.

    Parameters
    ----------
    graph : nx.DiGraph
        Original directed knowledge graph.
    drop_rate : float, default 0.10
        Fraction of edges to drop [0.0, 1.0].
    seed : int, default 42
        Deterministic random seed.

    Returns
    -------
    nx.DiGraph
        Perturbed graph with dropped edges.
    """
    import random

    rng = random.Random(seed)
    perturbed = graph.copy()
    edges = list(perturbed.edges())
    num_to_drop = int(len(edges) * drop_rate)
    if num_to_drop > 0 and edges:
        to_drop = rng.sample(edges, min(num_to_drop, len(edges)))
        perturbed.remove_edges_from(to_drop)
    return perturbed


def compute_rdf(f1_clean: float, f1_perturbed: float) -> float:
    """Calculate the Robustness Degradation Factor (RDF).

    .. math::
        \\text{RDF} = 1.0 - \\frac{F_1(\\text{perturbed})}{F_1(\\text{clean})}

    Parameters
    ----------
    f1_clean : float
        Performance score achieved on clean unperturbed inputs.
    f1_perturbed : float
        Performance score achieved on perturbed inputs.

    Returns
    -------
    float
        Degradation factor (0.0 means perfectly robust, 1.0 means complete collapse).
    """
    if f1_clean <= 0.0:
        return 0.0 if f1_perturbed <= 0.0 else 0.0  # noqa: RUF034 baseline
    rdf = 1.0 - (f1_perturbed / f1_clean)
    return float(max(-1.0, min(1.0, rdf)))


class NoiseRobustnessStrategy:
    """Strategy for evaluating pipeline robustness under text and graph perturbations.

    Measures model sensitivity to adversarial typos, sentence shuffling, entity synonyms,
    and relational noise, computing the Robustness Degradation Factor (RDF):

    .. math::
        \\text{RDF} = 1.0 - \\frac{F_1(\\text{perturbed})}{F_1(\\text{clean})}

    Parameters
    ----------
    base_strategy : EvaluationStrategy or None, optional
        Underlying evaluation strategy for clean evaluation. Defaults to ExtractionStrategy.
    typo_rate : float, default 0.05
        Simulated typographical mutation rate.
    drop_rate : float, default 0.10
        Edge dropout perturbation rate for graphs.
    synonyms : dict of str to str, optional
        Entity synonym swap dictionary.
    seed : int, default 42
        Deterministic random seed.
    max_rdf_threshold : float, default 0.25
        Maximum acceptable degradation factor threshold.
    """

    def __init__(
        self,
        base_strategy: EvaluationStrategy | None = None,
        typo_rate: float = 0.05,
        drop_rate: float = 0.10,
        synonyms: dict[str, str] | None = None,
        seed: int = 42,
        max_rdf_threshold: float = 0.25,
    ) -> None:
        self.base_strategy = base_strategy
        self.typo_rate = typo_rate
        self.drop_rate = drop_rate
        self.synonyms = synonyms or {}
        self.seed = seed
        self.max_rdf_threshold = max_rdf_threshold

    async def evaluate(
        self,
        predicted: Any,
        gold: Any,
        run_id: str,
        context: dict[str, Any] | None = None,
    ) -> list[EvaluationResult]:
        """Evaluate clean performance versus perturbed performance to calculate RDF.

        Parameters
        ----------
        predicted : Any
            Predicted pipeline representation (ArtifactCollection, TheoryNet, or nx.DiGraph).
        gold : Any
            Reference gold standard representation.
        run_id : str
            Run identifier.
        context : dict of str to Any, optional
            Evaluation options and metadata.

        Returns
        -------
        list of EvaluationResult
            Evaluation results containing clean metrics, perturbed metrics, and RDF.
        """
        ctx = context or {}
        strat = self.base_strategy or default_registry.infer(
            predicted=predicted, gold=gold
        )

        # 1. Clean evaluation
        clean_results = await strat.evaluate(predicted, gold, run_id, context=ctx)
        f1_clean = 0.0
        if clean_results and clean_results[0].metrics:
            m_dict = {m.name: m.value for m in clean_results[0].metrics}
            f1_clean = m_dict.get(
                "relation_f1",
                m_dict.get("f1", m_dict.get("mcc", clean_results[0].metrics[0].value)),
            )

        # 2. Generate perturbed representation
        perturbed_pred = self._perturb_representation(predicted)

        # 3. Perturbed evaluation
        pert_results = await strat.evaluate(
            perturbed_pred, gold, f"{run_id}_perturbed", context=ctx
        )
        f1_pert = 0.0
        if pert_results and pert_results[0].metrics:
            m_dict = {m.name: m.value for m in pert_results[0].metrics}
            f1_pert = m_dict.get(
                "relation_f1",
                m_dict.get("f1", m_dict.get("mcc", pert_results[0].metrics[0].value)),
            )

        # 4. Compute RDF
        rdf = compute_rdf(f1_clean, f1_pert)
        passes_threshold = rdf <= self.max_rdf_threshold
        outcome = (
            EvaluationOutcome.PASS
            if passes_threshold
            else EvaluationOutcome.WARNING
            if rdf <= self.max_rdf_threshold * 1.5
            else EvaluationOutcome.FAIL
        )

        metrics = [
            EvaluationMetric(
                name="rdf",
                value=rdf,
                unit="factor",
                threshold=self.max_rdf_threshold,
                passes_threshold=passes_threshold,
            ),
            EvaluationMetric(
                name="f1_clean",
                value=f1_clean,
                unit="score",
            ),
            EvaluationMetric(
                name="f1_perturbed",
                value=f1_pert,
                unit="score",
            ),
        ]

        markdown_report = (
            "## Noise & Perturbation Robustness Benchmarking Report\n\n"
            f"- **Robustness Degradation Factor (RDF):** {rdf:.4f} "
            f"({'Robust ☼' if passes_threshold else 'Degraded ❌'})\n"
            f"- **Clean Score ($F_1$ / $MCC$):** {f1_clean:.4f}\n"
            f"- **Perturbed Score:** {f1_pert:.4f}\n"
            f"- **Perturbation Config:** typo_rate={self.typo_rate}, drop_rate={self.drop_rate}\n"
        )

        result = EvaluationResult(
            run_id=run_id,
            evaluation_level=EvaluationLevel.STAGE,
            phase_name="Perturbation & Noise Robustness",
            dataset_ref=ctx.get("dataset_ref", "robustness_stress_test"),
            dataset_type=DatasetType.STRESS_TEST,
            metrics=metrics,
            outcome=outcome,
            robustness_factor=rdf,
            notes={
                "category": "stress_testing",
                "markdown_report": markdown_report,
                "typo_rate": str(self.typo_rate),
                "drop_rate": str(self.drop_rate),
            },
        )
        return [result]

    def _perturb_representation(self, pred: Any) -> Any:
        """Apply noise perturbations to predicted domain objects."""
        if isinstance(pred, nx.DiGraph):
            return apply_graph_perturbation(
                pred, drop_rate=self.drop_rate, seed=self.seed
            )

        if isinstance(pred, TheoryNet):
            import random

            rng = random.Random(self.seed)
            perturbed_atoms = [
                atom.model_copy(
                    update={
                        "text": apply_typo_noise(
                            atom.text, typo_rate=self.typo_rate, seed=self.seed
                        )
                    }
                )
                for atom in pred.atoms
            ]
            num_rels = int(len(pred.relations) * (1.0 - self.drop_rate))
            perturbed_rels = (
                rng.sample(pred.relations, max(1, num_rels))
                if pred.relations and num_rels > 0
                else []
            )
            return TheoryNet(atoms=perturbed_atoms, relations=perturbed_rels)

        if isinstance(pred, list):
            import random

            rng = random.Random(self.seed)
            num_keep = max(1, int(len(pred) * (1.0 - self.drop_rate)))
            return rng.sample(pred, min(num_keep, len(pred))) if pred else []

        return pred


class StrategyRegistry:
    """Registry maintaining available evaluation strategies and handling auto-inference."""

    def __init__(self) -> None:
        """Initialize the strategy registry with standard built-in strategies."""
        self._strategies: dict[
            str,
            type[EvaluationStrategy]
            | Callable[[], EvaluationStrategy]
            | EvaluationStrategy,
        ] = {}
        self._pipeline_builders: dict[str, Callable[..., Any]] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        """Register default strategies and pipeline factories."""
        self.register("structuralist", StructuralistStrategy)
        self.register("stnb", StructuralistStrategy)
        self.register("theorynet", StructuralistStrategy)
        self.register("l4", StructuralistStrategy)

        self.register("extraction", ExtractionStrategy)
        self.register("scierc", ExtractionStrategy)
        self.register("ner", ExtractionStrategy)
        self.register("re", ExtractionStrategy)
        self.register("l2", ExtractionStrategy)

        self.register("argumentation", ArgumentationStrategy)
        self.register("arg_microtexts", ArgumentationStrategy)
        self.register("l3", ArgumentationStrategy)

        self.register("robustness", NoiseRobustnessStrategy)
        self.register("perturbation", NoiseRobustnessStrategy)
        self.register("noise_robustness", NoiseRobustnessStrategy)
        self.register("stress_test", NoiseRobustnessStrategy)

        # Register default pipeline builders
        from episteme_pipeline.evaluation.pipelines import (
            build_l2_eval_pipeline,
            build_l3_eval_pipeline,
            build_l4_theorynet_eval_pipeline,
        )

        self.register_pipeline_builder(
            "structuralist", build_l4_theorynet_eval_pipeline
        )
        self.register_pipeline_builder("stnb", build_l4_theorynet_eval_pipeline)
        self.register_pipeline_builder("theorynet", build_l4_theorynet_eval_pipeline)
        self.register_pipeline_builder("l4", build_l4_theorynet_eval_pipeline)

        self.register_pipeline_builder("extraction", build_l2_eval_pipeline)
        self.register_pipeline_builder("scierc", build_l2_eval_pipeline)
        self.register_pipeline_builder("ner", build_l2_eval_pipeline)
        self.register_pipeline_builder("re", build_l2_eval_pipeline)
        self.register_pipeline_builder("l2", build_l2_eval_pipeline)

        self.register_pipeline_builder("argumentation", build_l3_eval_pipeline)
        self.register_pipeline_builder("arg_microtexts", build_l3_eval_pipeline)
        self.register_pipeline_builder("l3", build_l3_eval_pipeline)

        self.register_pipeline_builder("robustness", build_l2_eval_pipeline)
        self.register_pipeline_builder("perturbation", build_l2_eval_pipeline)
        self.register_pipeline_builder("stress_test", build_l2_eval_pipeline)

    def register_pipeline_builder(
        self,
        name: str,
        builder: Callable[..., Any],
    ) -> None:
        """Register a pipeline factory callable by name or dataset identifier.

        Parameters
        ----------
        name : str
            Unique key identifying the pipeline builder.
        builder : Callable
            Pipeline factory callable (e.g. `(event_emitter, in_memory) -> Pipeline`).
        """
        self._pipeline_builders[name.lower().strip()] = builder

    def get_pipeline_builder(self, name: str) -> Callable[..., Any]:
        """Retrieve a pipeline builder callable by name, strategy alias, or dynamic path.

        Parameters
        ----------
        name : str
            Registered name or fully-qualified function path ('module.path:func_name').

        Returns
        -------
        Callable
            Pipeline builder factory.

        Raises
        ------
        ValueError
            If the requested builder cannot be resolved.
        """
        key = name.lower().strip()
        if key in self._pipeline_builders:
            return self._pipeline_builders[key]

        # Check if an evaluation strategy with this key has build_pipeline
        if key in self._strategies:
            strat = self.get(key)
            try:
                build_fn = strat.build_pipeline
            except AttributeError:
                build_fn = None
            if callable(build_fn):
                return build_fn

        # Support dynamic import: 'my_module:build_pipeline' or 'my_module.build_pipeline'
        if ":" in name or "." in name:
            try:
                mod_path, fn_name = (
                    name.split(":", 1) if ":" in name else name.rsplit(".", 1)
                )
                mod = importlib.import_module(mod_path)
                fn = vars(mod)[fn_name]
                return fn
            except Exception as e:
                raise ValueError(
                    f"Failed to dynamically import pipeline builder '{name}': {e}"
                ) from e

        raise ValueError(
            f"Unknown pipeline builder: '{name}'. Available registered builders: {list(self._pipeline_builders.keys())}"
        )

    def register(
        self,
        name: str,
        strategy: type[EvaluationStrategy]
        | Callable[[], EvaluationStrategy]
        | EvaluationStrategy,
    ) -> None:
        """Register a strategy by name.

        Parameters
        ----------
        name : str
            Unique key identifying the strategy.
        strategy : type of EvaluationStrategy, Callable, or EvaluationStrategy
            Strategy instance, class, or factory.
        """
        self._strategies[name.lower().strip()] = strategy

    def get(self, name: str) -> EvaluationStrategy:
        """Retrieve an evaluation strategy by name or module path.

        Parameters
        ----------
        name : str
            Registered name or fully-qualified class path ('module.path:ClassName').

        Returns
        -------
        EvaluationStrategy
            Instantiated evaluation strategy.

        Raises
        ------
        ValueError
            If the requested strategy name cannot be resolved.
        """
        key = name.lower().strip()
        if key in self._strategies:
            strat = self._strategies[key]
            if isinstance(strat, type) or callable(strat):
                return strat()
            return strat

        # Support dynamic import: 'my_module:MyStrategy' or 'my_module.MyStrategy'
        if ":" in name or "." in name:
            try:
                mod_path, cls_name = (
                    name.split(":", 1) if ":" in name else name.rsplit(".", 1)
                )
                mod = importlib.import_module(mod_path)
                cls = vars(mod)[cls_name]
                return cls()
            except Exception as e:
                raise ValueError(
                    f"Failed to dynamically import evaluation strategy '{name}': {e}"
                ) from e

        raise ValueError(
            f"Unknown evaluation strategy: '{name}'. Available registered strategies: {list(self._strategies.keys())}"
        )

    def infer(
        self,
        predicted: Any = None,
        gold: Any = None,
        dataset_type: str | None = None,
    ) -> EvaluationStrategy:
        """Infer the appropriate evaluation strategy from inputs.

        Parameters
        ----------
        predicted : Any, optional
            Predicted pipeline representation.
        gold : Any, optional
            Gold standard benchmark representation or path.
        dataset_type : str, optional
            Declared dataset type (e.g. from manifest).

        Returns
        -------
        EvaluationStrategy
            Inferred strategy instance.
        """
        # 1. Match dataset_type if provided
        if dataset_type:
            dt_clean = dataset_type.lower().strip()
            if dt_clean in (
                "stress_test",
                "robustness",
                "perturbation",
                "noise_robustness",
            ):
                return self.get("robustness")
            if dt_clean in self._strategies:
                return self.get(dt_clean)

        # 2. Inspect gold path or structure
        if isinstance(gold, (str, Path)):
            g_str = str(gold).lower()
            if "stnb" in g_str or g_str.endswith(".jsonld") or "principia" in g_str:
                return self.get("structuralist")
            if "scierc" in g_str or "scifact" in g_str:
                return self.get("extraction")
            if "arg_microtexts" in g_str or "argument" in g_str:
                return self.get("argumentation")

        if isinstance(gold, dict):
            if "l2_entities" in gold or "l2_triples" in gold:
                return self.get("extraction")
            if "l3_atoms" in gold or "l3_relations" in gold:
                return self.get("argumentation")

        # 3. Inspect predicted / gold sequence representations
        if isinstance(predicted, (list, tuple)) and predicted:
            first = predicted[0]
            if isinstance(first, (L2Triple, L2Entity)):
                return self.get("extraction")
            if isinstance(first, (TheoryAtom, TheoryRelation)):
                return self.get("argumentation")

        if isinstance(gold, (list, tuple)) and gold:
            first = gold[0]
            if isinstance(first, (L2Triple, L2Entity)):
                return self.get("extraction")
            if isinstance(first, (TheoryAtom, TheoryRelation)):
                return self.get("argumentation")

        # 3. Inspect predicted representation
        if isinstance(predicted, (TheoryNet, em.TheoryGraph)):
            return self.get("structuralist")

        if isinstance(predicted, ArtifactCollection):
            p4 = Phase4ArtifactsView.from_collection(predicted)
            if p4.theory_atoms:
                return self.get("structuralist")
            p2 = Phase2ArtifactsView.from_collection(predicted)
            if p2.entities or p2.local_triples:
                return self.get("extraction")

        # Default fallback
        logger.debug("Falling back to default StructuralistStrategy for evaluation.")
        return self.get("structuralist")


default_registry = StrategyRegistry()

__all__ = [
    "ArgumentationStrategy",
    "EvaluationStrategy",
    "ExtractionStrategy",
    "NoiseRobustnessStrategy",
    "StrategyRegistry",
    "StructuralistStrategy",
    "apply_entity_synonym_swaps",
    "apply_graph_perturbation",
    "apply_sentence_shuffling",
    "apply_typo_noise",
    "compute_rdf",
    "default_registry",
]
