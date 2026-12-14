"""Validate SciFact claim and corpus JSON Lines and project grounded previews."""

from __future__ import annotations

from typing import Annotated, TypeVar

from episteme_contracts.scifact import SCIFACT_EVIDENCE_LABELS, scifact_verdict
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)

from episteme_studio.adapters.evaluation.benchmark_formats import Index, NonBlank
from episteme_studio.domain.evaluation import BenchmarkPreviewRecord

_DocumentKey = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]*)$")]
_Row = TypeVar("_Row", bound=BaseModel)


class SciFactEvidence(BaseModel):
    """One support or contradiction rationale with zero-based sentence indices."""

    sentences: list[Index] = Field(min_length=1)
    label: NonBlank

    @field_validator("label")
    @classmethod
    def _validate_label(cls, label: str) -> str:
        """Require a recognized support or contradiction label."""
        if label.upper() not in SCIFACT_EVIDENCE_LABELS:
            raise ValueError(f"Unknown SciFact evidence label {label!r}.")
        return label


class SciFactClaim(BaseModel):
    """A claim with gold rationale sets and cited abstract IDs."""

    id: Index
    claim: NonBlank
    evidence: dict[
        _DocumentKey, Annotated[list[SciFactEvidence], Field(min_length=1)]
    ] = Field(default_factory=dict)
    cited_doc_ids: list[Index] = Field(default_factory=list)


class SciFactAbstract(BaseModel):
    """A corpus document with sentences in source order."""

    doc_id: Index
    title: NonBlank
    abstract: list[NonBlank] = Field(min_length=1)


def _read_rows[Row: BaseModel](
    raw: str, model: type[_Row], resource: str
) -> list[_Row]:
    """Parse JSON Lines with errors that identify the resource and source line."""
    rows = []
    for number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(model.model_validate_json(line))
        except ValidationError as error:
            issue = error.errors(
                include_url=False, include_context=False, include_input=False
            )[0]
            location = ".".join(map(str, issue["loc"]))
            field = f", {location}" if location else ""
            raise ValueError(
                f"SciFact {resource} line {number}{field}: {issue['msg']}"
            ) from error
    if not rows:
        raise ValueError(f"SciFact {resource} contains no records.")
    return rows


def inspect_scifact(
    content: str, companion_content: str | None = None, *, preview_limit: int = 0
) -> tuple[list[BenchmarkPreviewRecord], int]:
    """Check claims and corpus references and return grounded preview rows."""
    claims = _read_rows(content, SciFactClaim, "claims")
    corpus: dict[str, SciFactAbstract] | None = None
    if companion_content is not None:
        corpus = {}
        for doc in _read_rows(companion_content, SciFactAbstract, "corpus"):
            key = str(doc.doc_id)
            if key in corpus:
                raise ValueError(f"SciFact corpus has duplicate doc_id {doc.doc_id}.")
            corpus[key] = doc

    records: list[BenchmarkPreviewRecord] = []
    seen: set[int] = set()
    for claim in claims:
        if claim.id in seen:
            raise ValueError(f"SciFact claims have duplicate id {claim.id}.")
        seen.add(claim.id)
        if corpus is not None:
            _check_corpus_references(claim, corpus)
        if len(records) < preview_limit:
            records.append(_preview_claim(claim, corpus))
    return records, len(claims)


def _check_corpus_references(
    claim: SciFactClaim, corpus: dict[str, SciFactAbstract]
) -> None:
    """Check cited and gold abstract IDs and zero-based rationale bounds."""
    for doc_id in claim.cited_doc_ids:
        if str(doc_id) not in corpus:
            raise ValueError(
                f"SciFact claim {claim.id} cites missing corpus doc_id {doc_id}."
            )
    for doc_id, groups in claim.evidence.items():
        if doc_id not in corpus:
            raise ValueError(
                f"SciFact claim {claim.id} evidence references missing corpus doc_id {doc_id}."
            )
        abstract = corpus[doc_id].abstract
        for group in groups:
            for index in group.sentences:
                if index >= len(abstract):
                    raise ValueError(
                        f"SciFact claim {claim.id} evidence sentence index {index} "
                        f"is outside doc_id {doc_id}'s abstract ({len(abstract)} sentences)."
                    )


def _preview_claim(
    claim: SciFactClaim, corpus: dict[str, SciFactAbstract] | None
) -> BenchmarkPreviewRecord:
    """Show claim verdict, cited IDs, and the annotated rationale sentence text."""
    evidence = {
        doc_id: [
            {
                "label": group.label,
                "sentences": group.sentences,
                "sentence_text": (
                    [corpus[doc_id].abstract[index] for index in group.sentences]
                    if corpus is not None
                    else []
                ),
            }
            for group in groups
        ]
        for doc_id, groups in claim.evidence.items()
    }
    category = (
        scifact_verdict(
            group.label for groups in claim.evidence.values() for group in groups
        )
        if "evidence" in claim.model_fields_set
        else "Unlabeled"
    )
    return BenchmarkPreviewRecord(
        record_id=str(claim.id),
        type="claim",
        class_or_category=category,
        label_or_text=claim.claim,
        extra={"cited_doc_ids": claim.cited_doc_ids, "evidence": evidence},
    )
