"""Two-tier honest baselines and external published prediction ingestion."""

from __future__ import annotations

from episteme_eval.baselines.base import (
    DEFAULT_BASELINE_PRICING,
    BaselineExecutionResult,
    BaselineUsageRecorder,
    EvalModelPorts,
    ModelPortsLike,
    PromptBundleLike,
    build_baseline_snapshot,
    capture_baseline_usage,
)
from episteme_eval.baselines.external import (
    ExternalPredictionFormat,
    ingest_external_baseline,
    ingest_external_baseline_bundle,
    normalize_argument_jsonl_prediction,
    normalize_brat_prediction,
    normalize_grapat_prediction,
    normalize_gt2kg_prediction,
    normalize_kggen_prediction,
)
from episteme_eval.baselines.tier0_floors import (
    BM25ChunkGraphReader,
    HeuristicClauseTripleFloor,
    LexicalBM25RetrievalFloor,
)
from episteme_eval.baselines.tier1_same_backbone import (
    FLAT_OPENIE_CHUNK_PROMPT,
    SINGLE_PASS_EXTRACTION_PROMPT,
    DenseChunkRAGBaseline,
    FlatChunkOpenIEOutput,
    FlatLLMOpenIEBaseline,
    SinglePassAtomItem,
    SinglePassEntityItem,
    SinglePassExtractionOutput,
    SinglePassRelationItem,
    SinglePassStructuredLLMBaseline,
    SinglePassTripleItem,
    compute_flat_openie_prompt_fingerprint,
    compute_single_pass_prompt_fingerprint,
)

__all__ = [
    "DEFAULT_BASELINE_PRICING",
    "FLAT_OPENIE_CHUNK_PROMPT",
    "SINGLE_PASS_EXTRACTION_PROMPT",
    "BM25ChunkGraphReader",
    "BaselineExecutionResult",
    "BaselineUsageRecorder",
    "DenseChunkRAGBaseline",
    "EvalModelPorts",
    "ExternalPredictionFormat",
    "FlatChunkOpenIEOutput",
    "FlatLLMOpenIEBaseline",
    "HeuristicClauseTripleFloor",
    "LexicalBM25RetrievalFloor",
    "ModelPortsLike",
    "PromptBundleLike",
    "SinglePassAtomItem",
    "SinglePassEntityItem",
    "SinglePassExtractionOutput",
    "SinglePassRelationItem",
    "SinglePassStructuredLLMBaseline",
    "SinglePassTripleItem",
    "build_baseline_snapshot",
    "capture_baseline_usage",
    "compute_flat_openie_prompt_fingerprint",
    "compute_single_pass_prompt_fingerprint",
    "ingest_external_baseline",
    "ingest_external_baseline_bundle",
    "normalize_argument_jsonl_prediction",
    "normalize_brat_prediction",
    "normalize_grapat_prediction",
    "normalize_gt2kg_prediction",
    "normalize_kggen_prediction",
]
