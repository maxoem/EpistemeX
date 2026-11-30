"""Pure structural protocol ports for Episteme components."""

from __future__ import annotations

from episteme_contracts.protocols.decision import (
    DecisionEngine,
    DecisionNoulResult,
    DecisionQuestion,
    DecisionScore,
    GleaningStoppingOracle,
    ModalStrengthResolver,
    ensure_decision_engine,
    ensure_decision_question,
    ensure_modal_strength_resolver,
)
from episteme_contracts.protocols.extractors import (
    CrossEncoder,
    EmbeddingModel,
    RelationReranker,
)
from episteme_contracts.protocols.phase import PhaseRunner, PipelineInput
from episteme_contracts.protocols.quality_gate import (
    EpistemicQualityGate,
    QualityGateResult,
    QualityGateViolationError,
    QualityGateWarning,
    ensure_quality_gate,
    ensure_quality_gates,
)
from episteme_contracts.protocols.query import (
    GraphHandle,
    GraphReader,
    TheorySubgraphQuery,
)

__all__ = [
    "CrossEncoder",
    "DecisionEngine",
    "DecisionNoulResult",
    "DecisionQuestion",
    "DecisionScore",
    "EmbeddingModel",
    "EpistemicQualityGate",
    "GleaningStoppingOracle",
    "GraphHandle",
    "GraphReader",
    "ModalStrengthResolver",
    "PhaseRunner",
    "PipelineInput",
    "QualityGateResult",
    "QualityGateViolationError",
    "QualityGateWarning",
    "RelationReranker",
    "TheorySubgraphQuery",
    "ensure_decision_engine",
    "ensure_decision_question",
    "ensure_modal_strength_resolver",
    "ensure_quality_gate",
    "ensure_quality_gates",
]
