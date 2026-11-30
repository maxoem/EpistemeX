"""Prompt data models and bundle schemas.

This module defines the ``StructuredPromptBundle`` schema used for configuring
prompt templates across extraction and classification phases.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class StructuredPromptBundle(BaseModel):
    """Container for multi-pass prompt templates and prompt management metadata.

    Attributes
    ----------
    direct_template : str
        Single-pass or direct constrained extraction prompt template.
    reasoning_template : str or None, optional
        Free-form reasoning prompt template (NL-to-Format pass 1).
    format_template : str or None, optional
        Format conversion prompt template (NL-to-Format pass 2).
    gleaning_template : str or None, optional
        Secondary extraction pass template for missed mentions/triples.
    decision_template : str or None, optional
        Decision question or rubric template for System 1 decision engine.
    decision_criteria : dict or list or None, optional
        Rubric criteria definitions or categorical option explanations.
    name : str or None, optional
        Canonical prompt name in prompt store (e.g. 'ner_extraction').
    version : int or str or None, optional
        Prompt version number or semver string from prompt provider.
    label : str or None, optional
        Deployment tag or label (e.g. 'production', 'staging').
    provider : str, default "default"
        Source provider identifier (e.g. 'default', 'langfuse', 'file').
    metadata : dict, default dict
        Provider-specific metadata and model parameters.
    """

    direct_template: str
    reasoning_template: str | None = None
    format_template: str | None = None
    gleaning_template: str | None = None
    decision_template: str | None = None
    decision_criteria: dict[str, str] | list[str] | None = None
    name: str | None = None
    version: int | str | None = None
    label: str | None = None
    provider: str = "default"
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_decision_question(
        self,
        type: str = "choice",
        format_kwargs: dict[str, Any] | None = None,
        alpha: float | None = None,
    ) -> Any:
        """Convert this bundle into a strongly-typed DecisionQuestion contract.

        Parameters
        ----------
        type : str, default "choice"
            Evaluation modality ('choice', 'noul', or 'score').
        format_kwargs : dict of str to Any or None, optional
            Keyword formatting arguments to interpolate into the template.
        alpha : float or None, optional
            Conformal prediction significance level.

        Returns
        -------
        DecisionQuestion
            Instantiated typed decision question specification.
        """
        from episteme_contracts.protocols.decision import DecisionQuestion

        return DecisionQuestion.from_bundle(
            bundle=self,
            type=type,  # type: ignore[arg-type]
            format_kwargs=format_kwargs,
            alpha=alpha,
        )

    def fingerprint(self) -> dict[str, Any]:
        """Return a deterministic JSON-serializable representation of prompt bundle state.

        Returns
        -------
        dict of str to Any
            Deterministic dictionary containing prompt templates, rubrics,
            and prompt management metadata.
        """
        return {
            "class": self.__class__.__name__,
            "name": self.name,
            "version": str(self.version) if self.version is not None else None,
            "label": self.label,
            "provider": self.provider,
            "direct_template": self.direct_template,
            "reasoning_template": self.reasoning_template,
            "format_template": self.format_template,
            "gleaning_template": self.gleaning_template,
            "decision_template": self.decision_template,
            "decision_criteria": self.decision_criteria,
            "metadata": self.metadata,
        }
