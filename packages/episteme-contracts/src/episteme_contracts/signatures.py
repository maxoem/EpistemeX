"""Versioned formal signature ledger contracts for neuro-symbolic verification.

Provides immutable, entity-anchored formal signature entries, Blind-Critic
amendment records, and versioned signature ledgers modeled after
:class:`~episteme_contracts.curation.EpistemicCurationLedger`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SignatureProvenance = Literal["human_verified", "hybrid_reviewed", "machine_draft"]


class FormalSignatureEntry(BaseModel):
    """Canonical formal signature binding anchored to an L2 entity or conception.

    Attributes
    ----------
    entry_id : str
        Unique deterministic identifier for this signature binding.
    entity_id : str
        Canonical ``L2Entity`` identifier bound to this formal symbol.
    conception_id : str or None, default None
        Optional ``EntityConception`` identifier when sense-disambiguated.
    symbol_name : str
        Canonical formal identifier (e.g., Lean 4 declaration or predicate name).
    lean_type : str
        Formal type signature string (e.g., ``Prop``, ``Entity -> Prop``).
    definition : str, default ""
        Optional formal definition body or axiom expression.
    provenance : SignatureProvenance, default "machine_draft"
        Trust provenance of this canonical signature entry.
    """

    model_config = ConfigDict(frozen=True)

    entry_id: str
    entity_id: str
    conception_id: str | None = None
    symbol_name: str
    lean_type: str
    definition: str = ""
    provenance: SignatureProvenance = "machine_draft"


class FormalSignatureAmendment(BaseModel):
    """Proposed or approved non-weakening amendment to a canonical signature.

    Attributes
    ----------
    amendment_id : str
        Unique identifier for this amendment proposal.
    entry_id : str
        Target :class:`FormalSignatureEntry` identifier being amended.
    new_lean_type : str
        Updated formal type signature string.
    new_definition : str, default ""
        Updated formal definition body.
    counterexample_ref : str or None, default None
        Reference to the concrete counterexample or disproof motivating the change.
    preserves_reachability : bool, default False
        Whether existing positive reachability witnesses remain preserved.
    approved : bool, default False
        Whether the amendment satisfied Blind-Critic review and is active.
    """

    model_config = ConfigDict(frozen=True)

    amendment_id: str
    entry_id: str
    new_lean_type: str
    new_definition: str = ""
    counterexample_ref: str | None = None
    preserves_reachability: bool = False
    approved: bool = False


class FormalSignatureLedger(BaseModel):
    """Immutable, versioned formal signature ledger acting as a held-out TCB.

    Attributes
    ----------
    version : int, default 1
        Monotonic ledger version incremented when amendments mint a child run.
    entries : list of FormalSignatureEntry, default []
        Canonical formal signature bindings indexed by entity or conception.
    amendments : list of FormalSignatureAmendment, default []
        Audit trail of signature amendments applied across run lineage.
    """

    model_config = ConfigDict(frozen=True)

    version: int = 1
    entries: list[FormalSignatureEntry] = Field(default_factory=list)
    amendments: list[FormalSignatureAmendment] = Field(default_factory=list)

    def entries_for_entity(self, entity_id: str) -> list[FormalSignatureEntry]:
        """Return all canonical signature entries bound to ``entity_id``.

        Parameters
        ----------
        entity_id : str
            Canonical ``L2Entity`` identifier.

        Returns
        -------
        list of FormalSignatureEntry
            Matching signature bindings in ledger order.
        """
        return [entry for entry in self.entries if entry.entity_id == entity_id]

    @classmethod
    def load_from_path(cls, path: str | Path) -> FormalSignatureLedger:
        """Load a serialized :class:`FormalSignatureLedger` JSON artifact from disk.

        Parameters
        ----------
        path : str or Path
            Filesystem path to the JSON ledger file.

        Returns
        -------
        FormalSignatureLedger
            Validated signature ledger instance.
        """
        content = Path(path).read_text(encoding="utf-8")
        return cls.model_validate_json(content)
