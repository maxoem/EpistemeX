from __future__ import annotations

from typing import TYPE_CHECKING, Any

from episteme_contracts.domain import (
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TheoryAtom,
    TheoryNet,
    TheoryRelation,
)
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from episteme_pipeline.runs.models import RunManifest, RunReport


class Phase1Output(BaseModel):
    documents: list[L1Document] = Field(default_factory=list)
    chunks: list[L1Chunk] = Field(default_factory=list)


class Phase2Output(BaseModel):
    entities: list[L2Entity] = Field(default_factory=list)
    local_triples: list[L2Triple] = Field(default_factory=list)


class Phase3Output(BaseModel):
    global_triples: list[L2Triple] = Field(default_factory=list)


class Phase4Output(BaseModel):
    theory_atoms: list[TheoryAtom] = Field(default_factory=list)
    theory_relations: list[TheoryRelation] = Field(default_factory=list)
    argument_relations: list[TheoryRelation] | None = None
    theory_net: TheoryNet | None = None
    qbaf: Any = None

    def model_post_init(self, context: Any, /) -> None:
        if self.argument_relations and not self.theory_relations:
            object.__setattr__(self, "theory_relations", self.argument_relations)
        elif self.theory_relations and not self.argument_relations:
            object.__setattr__(self, "argument_relations", self.theory_relations)


class Phase5Output(BaseModel):
    pass


class PipelineResult(BaseModel):
    """Result envelope for running (part of) the pipeline."""

    # Use explicit models to ensure required fields (e.g., run_id) exist.
    manifest: RunManifest | None = None
    artifacts: list[object] = Field(default_factory=list)
    report: RunReport | None = None


__all__ = [
    "Phase1Output",
    "Phase2Output",
    "Phase3Output",
    "Phase4Output",
    "Phase5Output",
    "PipelineResult",
]
