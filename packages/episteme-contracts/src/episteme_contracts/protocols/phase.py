"""Pure phase execution input and narrow phase runner protocol contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from episteme_contracts.curation import EpistemicCurationLedger
from episteme_contracts.domain import GlobalStructuralAnchor


@runtime_checkable
class PhaseRunner(Protocol):
    """Minimal structural protocol surface for pipeline phase runners."""

    name: str
    phase_key: str

    async def run(self, input: Any, context: Any = None) -> Any:
        """Execute this phase on ``input`` and return its output/artifacts."""
        ...


class PipelineInput(BaseModel):
    """
    Entry point for the full pipeline.

    Parameters
    ----------
    source_paths : list[str]
        File paths to the source documents to ingest and process.
    bib_paths : list[str | Path], optional
        Optional file paths to bibliography references (.bib), by default empty list.
    metadata : dict[str, str], optional
        Arbitrary execution metadata strings, by default empty dict.
    structural_anchor : GlobalStructuralAnchor | None, optional
        Global structural anchor coordinate system (ToC outline, document summary, and/or
        global thesis) for the target document or pipeline run, by default None.
    curation_ledger : EpistemicCurationLedger | None, optional
        Persistent Human-in-the-Loop constraint ledger, by default None.
    curation_ledger_path : str | Path | None, optional
        File path to load an EpistemicCurationLedger from disk, by default None.
    """

    source_paths: list[str]
    bib_paths: list[str | Path] = Field(default_factory=list)
    metadata: dict[str, str] = Field(default_factory=dict)
    structural_anchor: GlobalStructuralAnchor | None = None
    curation_ledger: EpistemicCurationLedger | None = None
    curation_ledger_path: str | Path | None = None

    def resolved_curation_ledger(self) -> EpistemicCurationLedger | None:
        """
        Resolve the active EpistemicCurationLedger instance.

        Returns
        -------
        EpistemicCurationLedger | None
            Ledger passed directly or loaded from curation_ledger_path.
        """
        if self.curation_ledger is not None:
            return self.curation_ledger
        if self.curation_ledger_path is not None:
            p = Path(self.curation_ledger_path)
            if p.exists():
                return EpistemicCurationLedger.load_from_path(p)
        return None
