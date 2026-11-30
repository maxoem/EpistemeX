"""
episteme-pipeline library.

Public API — import runtime orchestration and configs from here, and pure
contracts/schema/query ports from ``episteme_contracts``:

    from episteme_contracts import PipelineInput, SchemaConfig, DEFAULT_SCHEMA
    from episteme_pipeline import Pipeline, PipelineBuilder, PipelineConfig, ModelPorts
    from episteme_pipeline.protocols import (
        PhaseRunner,
        EntityGraph,
        FusionGraph,
        GraphWriter,
        PhaseCheckpointStore,
        ProcessingGraph,
        ProjectionGraph,
        NERExtractor,
        GlobalRelationExtractor,
        EntityLinker,
        ADUSegmenter,
        ACCClassifier,
        ARCClassifier,
        InstanceFusion,
        ArgumentClustering,
        TheoryFusion,
    )
"""

import warnings

from episteme_pipeline.config import (
    Phase1Config,
    Phase2Config,
    Phase3Config,
    Phase4Config,
    Phase5Config,
    PipelineConfig,
)
from episteme_pipeline.phases.phase2_entity_discovery import (
    CascadingEntityLinker,
    DenseEntityLinker,
    JevEntityLinker,
)
from episteme_pipeline.pipeline import Pipeline
from episteme_pipeline.protocols.argument_mining import (
    ACCClassifier,
    ADUSegmenter,
    ARCClassifier,
)
from episteme_pipeline.protocols.data_source import DataSourceAdapter
from episteme_pipeline.protocols.extraction_strategies import (
    EntityLinker,
    GlobalRelationExtractor,
    NERExtractor,
)
from episteme_pipeline.protocols.fusion import (
    ArgumentClustering,
    InstanceFusion,
    TheoryFusion,
)
from episteme_pipeline.protocols.graph_store import (
    EntityGraph,
    FusionGraph,
    GraphWriter,
    PhaseCheckpointStore,
    ProcessingGraph,
    ProjectionGraph,
)
from episteme_pipeline.protocols.phase_runner import PhaseRunner
from episteme_pipeline.runtime import (
    ArgumentMiningPorts,
    DecisionPorts,
    ExtractionPorts,
    ModelPorts,
    PipelineBuilder,
    RefinementPorts,
    StoragePorts,
)

# Suppress SyntaxWarning from graspologic 3rd-party library
warnings.filterwarnings("ignore", category=SyntaxWarning, module="graspologic.*")

__all__ = [
    "ACCClassifier",
    "ADUSegmenter",
    "ARCClassifier",
    "ArgumentClustering",
    "ArgumentMiningPorts",
    "CascadingEntityLinker",
    "DataSourceAdapter",
    "DecisionPorts",
    # Linkers
    "DenseEntityLinker",
    "EntityGraph",
    "EntityLinker",
    "ExtractionPorts",
    "FusionGraph",
    "GlobalRelationExtractor",
    "GraphWriter",
    "InstanceFusion",
    "JevEntityLinker",
    "ModelPorts",
    "NERExtractor",
    "Phase1Config",
    "Phase2Config",
    "Phase3Config",
    "Phase4Config",
    "Phase5Config",
    "PhaseCheckpointStore",
    # Protocols (ABCs)
    "PhaseRunner",
    # Orchestration
    "Pipeline",
    "PipelineBuilder",
    "PipelineConfig",
    "ProcessingGraph",
    "ProjectionGraph",
    "RefinementPorts",
    "StoragePorts",
    "TheoryFusion",
]
