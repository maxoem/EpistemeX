"""Validate Studio rubric ratings and construct canonical provenance records."""

from __future__ import annotations

import logging
from math import isfinite
from pathlib import Path

from episteme_contracts.evaluation import EvaluationJudgment, EvaluationRubric
from episteme_contracts.fingerprint import stable_fingerprint

from episteme_studio.domain.errors import (
    InvalidRubricAdjudicationError,
    RubricAdjudicationConflictError,
)
from episteme_studio.domain.evaluation import (
    RubricAdjudicationItem,
    RubricAdjudicationRequest,
)
from episteme_studio.security import resolve_safe_child

logger = logging.getLogger(__name__)


def list_rubric_definitions(directory: Path) -> list[EvaluationRubric]:
    """Load and validate provisioned rubric definitions from ``*.json`` files."""
    if not directory.is_dir():
        return []
    definitions: list[EvaluationRubric] = []
    for path in sorted(directory.glob("*.json")):
        if not path.is_file():
            continue
        try:
            rubric = EvaluationRubric.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            logger.warning("Skipping invalid rubric definition %s", path, exc_info=True)
            continue
        if rubric.rubric_id != path.stem:
            logger.warning(
                "Skipping rubric definition %s: rubric_id %r does not match filename stem %r",
                path,
                rubric.rubric_id,
                path.stem,
            )
            continue
        definitions.append(rubric)
    definitions.sort(key=lambda item: item.rubric_id)
    return definitions


def build_rubric_adjudications(
    directory: Path, request: RubricAdjudicationRequest
) -> list[RubricAdjudicationItem]:
    """Resolve one local rubric definition and validate the full batch of ratings."""
    try:
        path = resolve_safe_child(directory, f"{request.rubric_id}.json")
        rubric = EvaluationRubric.model_validate_json(path.read_bytes())
    except FileNotFoundError as exc:
        raise InvalidRubricAdjudicationError(
            f"No local definition for rubric '{request.rubric_id}'."
        ) from exc
    except ValueError as exc:
        raise InvalidRubricAdjudicationError(
            f"The local definition for rubric '{request.rubric_id}' is invalid."
        ) from exc

    criteria = {criterion.name: criterion for criterion in rubric.criteria}
    if rubric.rubric_id != request.rubric_id or len(criteria) != len(rubric.criteria):
        raise InvalidRubricAdjudicationError(
            f"Rubric '{request.rubric_id}' must have a matching ID and unique criteria."
        )
    criterion = criteria.get(request.criterion)
    if criterion is None:
        raise InvalidRubricAdjudicationError(
            f"Rubric '{rubric.rubric_id}' has no criterion '{request.criterion}'."
        )
    scores = {level.level: level.score for level in criterion.levels}
    if len(scores) != len(criterion.levels) or not all(map(isfinite, scores.values())):
        raise InvalidRubricAdjudicationError(
            f"Criterion '{criterion.name}' must have unique levels and finite scores."
        )

    fingerprint = stable_fingerprint(
        rubric.model_dump(mode="json", exclude={"created_at"})
    )
    records = []
    for item in request.items:
        if item.level not in scores:
            raise InvalidRubricAdjudicationError(
                f"Criterion '{criterion.name}' has no level '{item.level}'."
            )
        judgment = EvaluationJudgment(
            artifact_ref=item.artifact_ref,
            rubric_id=rubric.rubric_id,
            criterion=criterion.name,
            level=item.level,
            score=scores[item.level],
            reviewer_id=item.reviewer_id,
            run_id=request.run_id,
            notes=item.notes,
            **({"judged_at": item.judged_at} if item.judged_at is not None else {}),
        )
        records.append(
            RubricAdjudicationItem(
                adjudication_id=item.adjudication_id,
                rubric_fingerprint=fingerprint,
                judgment=judgment,
            )
        )
    return records


def validate_rubric_retry(
    item: RubricAdjudicationItem, prior: RubricAdjudicationItem
) -> None:
    """Reject changes to an existing record and allow a missing retry timestamp."""
    judgment = item.judgment
    if "judged_at" not in judgment.model_fields_set:
        judgment = judgment.model_copy(update={"judged_at": prior.judgment.judged_at})
    if item.model_copy(update={"judgment": judgment}) != prior:
        raise RubricAdjudicationConflictError(
            f"Rubric adjudication '{item.adjudication_id}' already records a different review."
        )
