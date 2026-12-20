"""Prompt provider implementations.

This module provides concrete implementations of the ``PromptProvider`` protocol,
including local defaults, Langfuse prompt management integration, and file-based loaders.
"""

from __future__ import annotations

import json
import logging
import re
import warnings
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from episteme_contracts.evaluation import FewShotExemplar, compute_episteme_prompt_fp
from episteme_contracts.fingerprint import stable_fingerprint

from episteme_pipeline.prompts.domain_neutral_prompts import (
    DOMAIN_NEUTRAL_ACC_DIRECT_PROMPT,
    DOMAIN_NEUTRAL_ACC_FORMAT_PROMPT,
    DOMAIN_NEUTRAL_ACC_REASONING_PROMPT,
    DOMAIN_NEUTRAL_ADU_SEGMENTATION_PROMPT,
    DOMAIN_NEUTRAL_ARC_DIRECT_PROMPT,
    DOMAIN_NEUTRAL_ARC_FORMAT_PROMPT,
    DOMAIN_NEUTRAL_ARC_REASONING_PROMPT,
    DOMAIN_NEUTRAL_AXIOM_GROUNDING_PROMPT,
    DOMAIN_NEUTRAL_CONCEPT_SPLIT_PROMPT,
    DOMAIN_NEUTRAL_DECISION_ACC_QUESTION,
    DOMAIN_NEUTRAL_DECISION_ARC_QUESTION,
    DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_CRITERIA,
    DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_QUESTION,
    DOMAIN_NEUTRAL_DECISION_CANONICAL_ELECTION_QUESTION,
    DOMAIN_NEUTRAL_DECISION_ENTHYMEME_RECOVERABILITY_QUESTION,
    DOMAIN_NEUTRAL_DECISION_GLEANING_QUESTION,
    DOMAIN_NEUTRAL_DECISION_OBSERVATION_GROUNDING_QUESTION,
    DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_CRITERIA,
    DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_QUESTION,
    DOMAIN_NEUTRAL_DECISION_RELEVANCE_CRITERIA,
    DOMAIN_NEUTRAL_DECISION_RELEVANCE_QUESTION,
    DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_CRITERIA,
    DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_QUESTION,
    DOMAIN_NEUTRAL_ENTITY_LINKING_PROMPT,
    DOMAIN_NEUTRAL_ENTITY_SYNTHESIS_PROMPT,
    DOMAIN_NEUTRAL_GLOBAL_RELATION_DIRECT_PROMPT,
    DOMAIN_NEUTRAL_GLOBAL_RELATION_FORMAT_PROMPT,
    DOMAIN_NEUTRAL_GLOBAL_RELATION_REASONING_PROMPT,
    DOMAIN_NEUTRAL_NER_DIRECT_PROMPT,
    DOMAIN_NEUTRAL_NER_FORMAT_PROMPT,
    DOMAIN_NEUTRAL_NER_GLEANING_PROMPT,
    DOMAIN_NEUTRAL_NER_REASONING_PROMPT,
    DOMAIN_NEUTRAL_PAIR_GATING_DECISION_PROMPT,
    DOMAIN_NEUTRAL_PREMISE_RECOVERY_PROMPT,
    DOMAIN_NEUTRAL_PROFILE_NAME,
    DOMAIN_NEUTRAL_PROFILE_VERSION,
)
from episteme_pipeline.prompts.models import StructuredPromptBundle


def _read_attr(obj: Any, reader: Callable[[Any], Any], default: Any = None) -> Any:
    """Read an explicit attribute from an optional external SDK object."""
    if obj is None:
        return default
    try:
        return reader(obj)
    except AttributeError:
        return default


if TYPE_CHECKING:
    from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.prompts.default_prompts import (
    ACC_DIRECT_PROMPT,
    ACC_FORMAT_PROMPT,
    ACC_REASONING_PROMPT,
    ADU_SEGMENTATION_PROMPT,
    ARC_DIRECT_PROMPT,
    ARC_FORMAT_PROMPT,
    ARC_REASONING_PROMPT,
    AXIOM_GROUNDING_PROMPT,
    CONCEPT_SPLIT_PROMPT,
    DECISION_ACC_CRITERIA,
    DECISION_ACC_QUESTION,
    DECISION_ARC_CRITERIA,
    DECISION_ARC_QUESTION,
    DECISION_BORDERLINE_MERGE_CRITERIA,
    DECISION_BORDERLINE_MERGE_QUESTION,
    DECISION_BOUNDARY_CRITERIA,
    DECISION_BOUNDARY_QUESTION,
    DECISION_CANONICAL_ELECTION_QUESTION,
    DECISION_ENTHYMEME_RECOVERABILITY_QUESTION,
    DECISION_EPISTEMIC_RELEVANCE_CRITERIA,
    DECISION_EPISTEMIC_RELEVANCE_QUESTION,
    DECISION_OBSERVATION_GROUNDING_QUESTION,
    DECISION_POLYSEMY_DISAMBIGUATION_CRITERIA,
    DECISION_POLYSEMY_DISAMBIGUATION_QUESTION,
    DECISION_THEORY_FUSION_CRITERIA,
    DECISION_THEORY_FUSION_QUESTION,
    ENTITY_LINKING_PROMPT,
    ENTITY_SYNTHESIS_PROMPT,
    GLOBAL_RELATION_DIRECT_PROMPT,
    GLOBAL_RELATION_FORMAT_PROMPT,
    GLOBAL_RELATION_REASONING_PROMPT,
    NER_DIRECT_PROMPT,
    NER_FORMAT_PROMPT,
    NER_GLEANING_PROMPT,
    NER_REASONING_PROMPT,
    PAIR_GATING_DECISION_PROMPT,
    PREMISE_RECOVERY_PROMPT,
)
from episteme_pipeline.protocols.prompts import PromptProvider

logger = logging.getLogger(__name__)


def _mustache_to_python_format(template: str) -> str:
    """Convert Mustache-style ``{{var}}`` variables to Python format ``{var}``.

    Preserves escaped JSON braces ``{{`` and ``}}`` when they do not represent
    valid variable names.

    Parameters
    ----------
    template : str
        Input template containing potential Mustache variable tags.

    Returns
    -------
    str
        Converted template string compatible with Python ``str.format``.
    """
    # Matches {{ identifier }} or {{identifier}}
    pattern = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
    return pattern.sub(r"{\1}", template)


def _populate_pipeline_prompts(
    provider: PromptProvider,
    config: PipelineConfig,
    label_or_version: str | int = "production",
) -> PipelineConfig:
    """Populate all phase and refinement prompt bundles on a PipelineConfig.

    Parameters
    ----------
    provider : PromptProvider
        Prompt provider resolving bundles by canonical name.
    config : PipelineConfig
        Target configuration instance.
    label_or_version : str or int, default "production"
        Target deployment label or version identifier.

    Returns
    -------
    PipelineConfig
        Populated configuration instance.
    """
    config.phase2.ner_prompts = provider.get_bundle("ner_extraction", label_or_version)
    config.phase2.entity_linking_prompts = provider.get_bundle(
        "entity_linking", label_or_version
    )
    config.phase2.entity_linking_prompt_template = (
        config.phase2.entity_linking_prompts.direct_template
    )
    config.phase3.global_relation_prompts = provider.get_bundle(
        "global_relation", label_or_version
    )
    config.phase4_maturation.entity_synthesis_prompts = provider.get_bundle(
        "entity_synthesis", label_or_version
    )
    config.phase4.adu_segmentation_prompts = provider.get_bundle(
        "adu_segmentation", label_or_version
    )
    config.phase4.adu_segmentation_prompt_template = (
        config.phase4.adu_segmentation_prompts.direct_template
    )
    config.phase4.acc_prompts = provider.get_bundle(
        "acc_classification", label_or_version
    )
    config.phase4.arc_prompts = provider.get_bundle(
        "arc_classification", label_or_version
    )
    config.phase3b.verification.borderline_merge_prompts = provider.get_bundle(
        "decision_borderline_merge", label_or_version
    )
    config.phase3b.verification.canonical_election_prompts = provider.get_bundle(
        "decision_canonical_election", label_or_version
    )
    config.phase5.gating.prompt_bundle = provider.get_bundle(
        "decision_theory_fusion", label_or_version
    )
    config.refinement.concept_split_prompts = provider.get_bundle(
        "concept_split", label_or_version
    )
    config.refinement.premise_recovery_prompts = provider.get_bundle(
        "premise_recovery", label_or_version
    )
    config.refinement.axiom_grounding_prompts = provider.get_bundle(
        "axiom_grounding", label_or_version
    )
    return config


class DefaultPromptProvider:
    """Default prompt provider serving built-in prompt templates.

    This provider serves the standard baseline prompt templates defined in
    ``episteme_pipeline.prompts.default_prompts`` without external network dependencies.
    """

    def __init__(self) -> None:
        self._bundles: dict[str, StructuredPromptBundle] = {
            "ner_extraction": StructuredPromptBundle(
                direct_template=NER_DIRECT_PROMPT,
                reasoning_template=NER_REASONING_PROMPT,
                format_template=NER_FORMAT_PROMPT,
                gleaning_template=NER_GLEANING_PROMPT,
                name="ner_extraction",
                provider="default",
            ),
            "entity_linking": StructuredPromptBundle(
                direct_template=ENTITY_LINKING_PROMPT,
                name="entity_linking",
                provider="default",
            ),
            "global_relation": StructuredPromptBundle(
                direct_template=GLOBAL_RELATION_DIRECT_PROMPT,
                reasoning_template=GLOBAL_RELATION_REASONING_PROMPT,
                format_template=GLOBAL_RELATION_FORMAT_PROMPT,
                decision_template=PAIR_GATING_DECISION_PROMPT,
                name="global_relation",
                provider="default",
            ),
            "decision_pair_gating": StructuredPromptBundle(
                direct_template=PAIR_GATING_DECISION_PROMPT,
                decision_template=PAIR_GATING_DECISION_PROMPT,
                name="decision_pair_gating",
                provider="default",
            ),
            "entity_synthesis": StructuredPromptBundle(
                direct_template=ENTITY_SYNTHESIS_PROMPT,
                name="entity_synthesis",
                provider="default",
            ),
            "adu_segmentation": StructuredPromptBundle(
                direct_template=ADU_SEGMENTATION_PROMPT,
                name="adu_segmentation",
                provider="default",
            ),
            "acc_classification": StructuredPromptBundle(
                direct_template=ACC_DIRECT_PROMPT,
                reasoning_template=ACC_REASONING_PROMPT,
                format_template=ACC_FORMAT_PROMPT,
                decision_template=DECISION_ACC_QUESTION,
                decision_criteria=DECISION_ACC_CRITERIA,
                name="acc_classification",
                provider="default",
            ),
            "arc_classification": StructuredPromptBundle(
                direct_template=ARC_DIRECT_PROMPT,
                reasoning_template=ARC_REASONING_PROMPT,
                format_template=ARC_FORMAT_PROMPT,
                decision_template=DECISION_ARC_QUESTION,
                decision_criteria=DECISION_ARC_CRITERIA,
                name="arc_classification",
                provider="default",
            ),
            "decision_epistemic_relevance": StructuredPromptBundle(
                direct_template=DECISION_EPISTEMIC_RELEVANCE_QUESTION,
                decision_criteria=DECISION_EPISTEMIC_RELEVANCE_CRITERIA,
                name="decision_epistemic_relevance",
                provider="default",
            ),
            "decision_boundary": StructuredPromptBundle(
                direct_template=DECISION_BOUNDARY_QUESTION,
                decision_criteria=DECISION_BOUNDARY_CRITERIA,
                name="decision_boundary",
                provider="default",
            ),
            "decision_borderline_merge": StructuredPromptBundle(
                direct_template="Name: {name}\nType: {type}\nEnvelope: {envelope}\n1-Hop Relational Neighborhood: {relations}",
                decision_template=DECISION_BORDERLINE_MERGE_QUESTION,
                decision_criteria=DECISION_BORDERLINE_MERGE_CRITERIA,
                name="decision_borderline_merge",
                provider="default",
            ),
            "decision_canonical_election": StructuredPromptBundle(
                direct_template="Name: {name}. Context: {context}",
                decision_template=DECISION_CANONICAL_ELECTION_QUESTION,
                name="decision_canonical_election",
                provider="default",
            ),
            "decision_theory_fusion": StructuredPromptBundle(
                direct_template="Cluster Size: {cluster_node_count}\nMembers: {cluster_members}",
                decision_template=DECISION_THEORY_FUSION_QUESTION,
                decision_criteria=DECISION_THEORY_FUSION_CRITERIA,
                name="decision_theory_fusion",
                provider="default",
            ),
            "concept_split": StructuredPromptBundle(
                direct_template=CONCEPT_SPLIT_PROMPT,
                decision_template=DECISION_POLYSEMY_DISAMBIGUATION_QUESTION,
                decision_criteria=DECISION_POLYSEMY_DISAMBIGUATION_CRITERIA,
                name="concept_split",
                provider="default",
            ),
            "premise_recovery": StructuredPromptBundle(
                direct_template=PREMISE_RECOVERY_PROMPT,
                decision_template=DECISION_ENTHYMEME_RECOVERABILITY_QUESTION,
                name="premise_recovery",
                provider="default",
            ),
            "axiom_grounding": StructuredPromptBundle(
                direct_template=AXIOM_GROUNDING_PROMPT,
                decision_template=DECISION_OBSERVATION_GROUNDING_QUESTION,
                name="axiom_grounding",
                provider="default",
            ),
        }
        # Add common aliases
        self._aliases = {
            "ner": "ner_extraction",
            "linking": "entity_linking",
            "global_relations": "global_relation",
            "pair_gating": "decision_pair_gating",
            "decision_pair_gating": "decision_pair_gating",
            "pair_gating_decision": "decision_pair_gating",
            "synthesis": "entity_synthesis",
            "maturation": "entity_synthesis",
            "adu": "adu_segmentation",
            "acc": "acc_classification",
            "arc": "arc_classification",
            "decision_acc": "acc_classification",
            "acc_decision": "acc_classification",
            "decision_arc": "arc_classification",
            "arc_decision": "arc_classification",
            "decision_relevance": "decision_epistemic_relevance",
            "epistemic_relevance": "decision_epistemic_relevance",
            "boundary": "decision_boundary",
            "borderline_merge": "decision_borderline_merge",
            "decision_borderline_merge": "decision_borderline_merge",
            "canonical_election": "decision_canonical_election",
            "decision_canonical_election": "decision_canonical_election",
            "theory_fusion": "decision_theory_fusion",
            "decision_theory_fusion": "decision_theory_fusion",
            "concept_splitting": "concept_split",
            "polysemy_split": "concept_split",
            "enthymeme_recovery": "premise_recovery",
            "observation_grounding": "axiom_grounding",
        }

    def _normalize_name(self, prompt_name: str) -> str:
        """Resolve canonical prompt name from aliases."""
        cleaned = prompt_name.strip().lower()
        return self._aliases.get(cleaned, cleaned)

    def get_bundle(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> StructuredPromptBundle:
        """Retrieve default structured prompt bundle.

        Parameters
        ----------
        prompt_name : str
            Canonical prompt name or registered alias.
        label_or_version : str or int, default "production"
            Ignored for default provider.

        Returns
        -------
        StructuredPromptBundle
            Default structured prompt bundle.

        Raises
        ------
        KeyError
            If prompt_name is unrecognized.
        """
        canonical = self._normalize_name(prompt_name)
        if canonical not in self._bundles:
            raise KeyError(
                f"Unknown prompt name {prompt_name!r}. Available: {sorted(self._bundles.keys())}"
            )
        bundle = self._bundles[canonical]
        if isinstance(label_or_version, str) and label_or_version != "production":
            return bundle.model_copy(update={"label": label_or_version})
        return bundle.model_copy()

    def get_template(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> str:
        """Retrieve direct prompt template string.

        Parameters
        ----------
        prompt_name : str
            Canonical prompt name or registered alias.
        label_or_version : str or int, default "production"
            Ignored for default provider.

        Returns
        -------
        str
            Direct prompt template string.
        """
        bundle = self.get_bundle(prompt_name, label_or_version)
        return bundle.direct_template

    def populate_config(
        self, config: PipelineConfig, label_or_version: str | int = "production"
    ) -> PipelineConfig:
        """Populate all phase prompts on a PipelineConfig.

        Parameters
        ----------
        config : PipelineConfig
            Target configuration instance.
        label_or_version : str or int, default "production"
            Target deployment label or version identifier.

        Returns
        -------
        PipelineConfig
            Populated configuration instance.
        """
        return _populate_pipeline_prompts(self, config, label_or_version)


class DomainNeutralPromptProvider(DefaultPromptProvider):
    """Canonical frozen domain-neutral prompt provider for ``zero_tuning_schema_only``.

    Serves templates free of philosophy-of-science personas and hardcoded German
    epistemic fields, leaving ``decision_criteria=None`` on ACC and ARC bundles
    so ``JevACCClassifier`` and ``JevARCClassifier`` derive rubrics strictly from
    the active ``SchemaConfig``.
    """

    def __init__(self) -> None:
        super().__init__()
        version = DOMAIN_NEUTRAL_PROFILE_VERSION
        label = "frozen"
        provider = DOMAIN_NEUTRAL_PROFILE_NAME
        self._bundles = {
            "ner_extraction": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_NER_DIRECT_PROMPT,
                reasoning_template=DOMAIN_NEUTRAL_NER_REASONING_PROMPT,
                format_template=DOMAIN_NEUTRAL_NER_FORMAT_PROMPT,
                gleaning_template=DOMAIN_NEUTRAL_NER_GLEANING_PROMPT,
                decision_template=DOMAIN_NEUTRAL_DECISION_GLEANING_QUESTION,
                name="ner_extraction",
                version=version,
                label=label,
                provider=provider,
            ),
            "entity_linking": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_ENTITY_LINKING_PROMPT,
                name="entity_linking",
                version=version,
                label=label,
                provider=provider,
            ),
            "global_relation": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_GLOBAL_RELATION_DIRECT_PROMPT,
                reasoning_template=DOMAIN_NEUTRAL_GLOBAL_RELATION_REASONING_PROMPT,
                format_template=DOMAIN_NEUTRAL_GLOBAL_RELATION_FORMAT_PROMPT,
                decision_template=DOMAIN_NEUTRAL_PAIR_GATING_DECISION_PROMPT,
                name="global_relation",
                version=version,
                label=label,
                provider=provider,
            ),
            "decision_pair_gating": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_PAIR_GATING_DECISION_PROMPT,
                decision_template=DOMAIN_NEUTRAL_PAIR_GATING_DECISION_PROMPT,
                name="decision_pair_gating",
                version=version,
                label=label,
                provider=provider,
            ),
            "entity_synthesis": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_ENTITY_SYNTHESIS_PROMPT,
                name="entity_synthesis",
                version=version,
                label=label,
                provider=provider,
            ),
            "adu_segmentation": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_ADU_SEGMENTATION_PROMPT,
                name="adu_segmentation",
                version=version,
                label=label,
                provider=provider,
            ),
            "acc_classification": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_ACC_DIRECT_PROMPT,
                reasoning_template=DOMAIN_NEUTRAL_ACC_REASONING_PROMPT,
                format_template=DOMAIN_NEUTRAL_ACC_FORMAT_PROMPT,
                decision_template=DOMAIN_NEUTRAL_DECISION_ACC_QUESTION,
                decision_criteria=None,
                name="acc_classification",
                version=version,
                label=label,
                provider=provider,
            ),
            "arc_classification": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_ARC_DIRECT_PROMPT,
                reasoning_template=DOMAIN_NEUTRAL_ARC_REASONING_PROMPT,
                format_template=DOMAIN_NEUTRAL_ARC_FORMAT_PROMPT,
                decision_template=DOMAIN_NEUTRAL_DECISION_ARC_QUESTION,
                decision_criteria=None,
                name="arc_classification",
                version=version,
                label=label,
                provider=provider,
            ),
            "decision_epistemic_relevance": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_DECISION_RELEVANCE_QUESTION,
                decision_criteria=DOMAIN_NEUTRAL_DECISION_RELEVANCE_CRITERIA,
                name="decision_epistemic_relevance",
                version=version,
                label=label,
                provider=provider,
            ),
            "decision_boundary": StructuredPromptBundle(
                direct_template=DECISION_BOUNDARY_QUESTION,
                decision_criteria=DECISION_BOUNDARY_CRITERIA,
                name="decision_boundary",
                version=version,
                label=label,
                provider=provider,
            ),
            "decision_borderline_merge": StructuredPromptBundle(
                direct_template="Name: {name}\nType: {type}\nEnvelope: {envelope}\n1-Hop Relational Neighborhood: {relations}",
                decision_template=DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_QUESTION,
                decision_criteria=DOMAIN_NEUTRAL_DECISION_BORDERLINE_MERGE_CRITERIA,
                name="decision_borderline_merge",
                version=version,
                label=label,
                provider=provider,
            ),
            "decision_canonical_election": StructuredPromptBundle(
                direct_template="Name: {name}. Context: {context}",
                decision_template=DOMAIN_NEUTRAL_DECISION_CANONICAL_ELECTION_QUESTION,
                name="decision_canonical_election",
                version=version,
                label=label,
                provider=provider,
            ),
            "decision_theory_fusion": StructuredPromptBundle(
                direct_template="Cluster Size: {cluster_node_count}\nMembers: {cluster_members}",
                decision_template=DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_QUESTION,
                decision_criteria=DOMAIN_NEUTRAL_DECISION_THEORY_FUSION_CRITERIA,
                name="decision_theory_fusion",
                version=version,
                label=label,
                provider=provider,
            ),
            "concept_split": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_CONCEPT_SPLIT_PROMPT,
                decision_template=DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_QUESTION,
                decision_criteria=DOMAIN_NEUTRAL_DECISION_POLYSEMY_DISAMBIGUATION_CRITERIA,
                name="concept_split",
                version=version,
                label=label,
                provider=provider,
            ),
            "premise_recovery": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_PREMISE_RECOVERY_PROMPT,
                decision_template=DOMAIN_NEUTRAL_DECISION_ENTHYMEME_RECOVERABILITY_QUESTION,
                name="premise_recovery",
                version=version,
                label=label,
                provider=provider,
            ),
            "axiom_grounding": StructuredPromptBundle(
                direct_template=DOMAIN_NEUTRAL_AXIOM_GROUNDING_PROMPT,
                decision_template=DOMAIN_NEUTRAL_DECISION_OBSERVATION_GROUNDING_QUESTION,
                name="axiom_grounding",
                version=version,
                label=label,
                provider=provider,
            ),
        }

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint payload for the full domain-neutral profile.

        Returns
        -------
        dict of str to Any
            Deterministic dictionary containing profile metadata and per-bundle
            SHA-256 fingerprints sorted by canonical prompt name.
        """
        return {
            "class": self.__class__.__name__,
            "profile_name": DOMAIN_NEUTRAL_PROFILE_NAME,
            "version": DOMAIN_NEUTRAL_PROFILE_VERSION,
            "bundles": {
                name: stable_fingerprint(self._bundles[name].fingerprint())
                for name in sorted(self._bundles)
            },
        }

    def bundle_fingerprint(self) -> str:
        """Return the aggregate SHA-256 hex digest for all domain-neutral bundles.

        Returns
        -------
        str
            64-character lowercase hexadecimal SHA-256 digest.
        """
        return stable_fingerprint(self.fingerprint())

    def populate_config(
        self, config: PipelineConfig, label_or_version: str | int = "frozen"
    ) -> PipelineConfig:
        """Populate a ``PipelineConfig`` with domain-neutral bundles and safe defaults.

        Disables philosophical epistemic relevance gating and optional German
        Schurz epistemic status/scope fields so open-domain KG and argument
        benchmarks run strictly schema-driven.

        Parameters
        ----------
        config : PipelineConfig
            Target pipeline configuration instance.
        label_or_version : str or int, default "frozen"
            Prompt label attached to populated bundles.

        Returns
        -------
        PipelineConfig
            Populated configuration instance.
        """
        _populate_pipeline_prompts(self, config, label_or_version)
        config.phase1.enable_epistemic_relevance_gating = False
        config.phase1.relevance_gating_scope = "disabled"
        config.phase1.epistemic_relevance_prompts = self.get_bundle(
            "decision_epistemic_relevance", label_or_version
        )
        config.phase4.include_schurz_epistemic_fields = False
        return config


def prompts_domain_neutral() -> DomainNeutralPromptProvider:
    """Return a fresh canonical frozen domain-neutral prompt provider.

    Returns
    -------
    DomainNeutralPromptProvider
        Provider serving the ``prompts_domain_neutral`` bundle set.
    """
    return DomainNeutralPromptProvider()


class LangfusePromptProvider:
    """Prompt provider backed by Langfuse Prompt Management.

    Fetches managed prompts from Langfuse by name and label/version. If prompts
    do not exist in Langfuse, can automatically upload and version default prompt
    bundles. If Langfuse is unreachable or unconfigured, falls back to a delegate provider.

    Parameters
    ----------
    client : Any, optional
        Langfuse client instance (e.g., ``langfuse.Langfuse`` or ``langfuse.get_client()``).
        If None, attempts to resolve the active Langfuse client.
    fallback : PromptProvider, optional
        Fallback prompt provider used on fetch errors or missing prompts.
        Defaults to ``DefaultPromptProvider``.
    convert_mustache : bool, default True
        Whether to convert Mustache ``{{var}}`` variables into Python ``{var}`` format.
    auto_create_missing : bool, default True
        Whether to automatically create default prompt bundles in Langfuse if they
        do not yet exist.
    """

    def __init__(
        self,
        client: Any = None,
        fallback: PromptProvider | None = None,
        convert_mustache: bool = True,
        auto_create_missing: bool = True,
    ) -> None:
        self.fallback: PromptProvider = fallback or DefaultPromptProvider()
        self.convert_mustache = convert_mustache
        self.auto_create_missing = auto_create_missing
        self._client = client

    @property
    def client(self) -> Any:
        """Lazy-resolve active Langfuse client."""
        if self._client is None:
            try:
                from langfuse import get_client

                self._client = get_client()
            except Exception as exc:  # noqa: BLE001 baseline
                logger.debug("Could not resolve default Langfuse client: %s", exc)
                self._client = None
        return self._client

    def _fetch_langfuse_prompt(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> Any | None:
        """Fetch raw prompt object from Langfuse client."""
        client = self.client
        if client is None:
            warnings.warn(
                f"Langfuse client is not initialized or unreachable for prompt {prompt_name!r}; "
                f"falling back to default provider.",
                UserWarning,
                stacklevel=2,
            )
            return None

        kwargs: dict[str, Any] = {"name": prompt_name}
        if isinstance(label_or_version, int):
            kwargs["version"] = label_or_version
        else:
            kwargs["label"] = str(label_or_version)

        try:
            get_prompt_fn = client.get_prompt
        except AttributeError:
            get_prompt_fn = None
        if not callable(get_prompt_fn):
            return None

        try:
            return get_prompt_fn(**kwargs)
        except Exception as exc:  # noqa: BLE001 baseline
            msg = (
                f"Failed to fetch prompt {prompt_name!r} (label/version={label_or_version!r}) "
                f"from Langfuse: {exc}; falling back to default provider."
            )
            logger.warning(msg)
            warnings.warn(msg, UserWarning, stacklevel=2)
        return None

    def create_prompt(
        self,
        name: str,
        template: str,
        labels: list[str] | None = None,
        tags: list[str] | None = None,
        config: dict[str, Any] | None = None,
        commit_message: str | None = None,
    ) -> Any:
        """Create or version a prompt template in Langfuse.

        Parameters
        ----------
        name : str
            Unique identifier of the prompt in Langfuse.
        template : str
            The prompt template string.
        labels : list of str, optional
            Deployment labels (e.g., ['production']). Defaults to ['production'].
        tags : list of str, optional
            Categorization tags. Defaults to ['episteme', 'default'].
        config : dict, optional
            Hyperparameters or model configuration metadata to attach.
        commit_message : str, optional
            Commit log message for prompt version tracking.

        Returns
        -------
        Any
            The created Langfuse prompt client instance, or None if Langfuse is unreachable.
        """
        client = self.client
        try:
            create_prompt_fn = client.create_prompt if client is not None else None
        except AttributeError:
            create_prompt_fn = None
        if not callable(create_prompt_fn):
            warnings.warn(
                f"Langfuse client is not initialized; cannot create prompt {name!r}.",
                UserWarning,
                stacklevel=2,
            )
            return None

        try:
            return client.create_prompt(
                name=name,
                prompt=template,
                labels=labels or ["production"],
                tags=tags or ["episteme", "default"],
                type="text",
                config=config,
                commit_message=commit_message
                or f"Registered prompt {name} from Episteme",
            )
        except Exception as exc:  # noqa: BLE001 baseline
            msg = f"Failed to create prompt {name!r} in Langfuse: {exc}"
            logger.warning(msg)
            warnings.warn(msg, UserWarning, stacklevel=2)
            return None

    def create_bundle(
        self,
        name: str,
        bundle: StructuredPromptBundle,
        label: str = "production",
        tags: list[str] | None = None,
        commit_message: str | None = None,
    ) -> StructuredPromptBundle:
        """Create and version all templates in a StructuredPromptBundle in Langfuse.

        Parameters
        ----------
        name : str
            Base prompt name.
        bundle : StructuredPromptBundle
            Bundle containing direct, reasoning, format, and gleaning templates.
        label : str, default "production"
            Deployment label to assign to the newly created prompts.
        tags : list of str, optional
            Tags to attach in Langfuse.
        commit_message : str, optional
            Commit message for the Langfuse version history.

        Returns
        -------
        StructuredPromptBundle
            Enriched prompt bundle carrying Langfuse version metadata.
        """
        labels = [label]
        tags = tags or ["episteme", "default"]

        direct_obj = self.create_prompt(
            name=name,
            template=bundle.direct_template,
            labels=labels,
            tags=tags,
            config=bundle.metadata,
            commit_message=commit_message or f"Direct prompt for {name}",
        )

        if bundle.reasoning_template:
            self.create_prompt(
                name=f"{name}_reasoning",
                template=bundle.reasoning_template,
                labels=labels,
                tags=tags,
                commit_message=commit_message or f"Reasoning prompt for {name}",
            )

        if bundle.format_template:
            self.create_prompt(
                name=f"{name}_format",
                template=bundle.format_template,
                labels=labels,
                tags=tags,
                commit_message=commit_message or f"Format prompt for {name}",
            )

        if bundle.gleaning_template:
            self.create_prompt(
                name=f"{name}_gleaning",
                template=bundle.gleaning_template,
                labels=labels,
                tags=tags,
                commit_message=commit_message or f"Gleaning prompt for {name}",
            )

        if bundle.decision_template:
            self.create_prompt(
                name=f"{name}_decision",
                template=bundle.decision_template,
                labels=labels,
                tags=tags,
                commit_message=commit_message or f"Decision prompt for {name}",
            )

        version = _read_attr(direct_obj, lambda o: o.version, bundle.version)
        return bundle.model_copy(
            update={
                "name": name,
                "version": version,
                "label": label,
                "provider": "langfuse" if direct_obj is not None else bundle.provider,
            }
        )

    def sync_defaults_to_langfuse(
        self,
        label: str = "production",
        overwrite: bool = False,
        tags: list[str] | None = None,
    ) -> dict[str, StructuredPromptBundle]:
        """Sync all default structured prompt bundles into Langfuse.

        Iterates over all standard default prompt bundles (NER, entity linking,
        global relations, entity synthesis, ADU segmentation, ACC, ARC). If a prompt
        does not exist in Langfuse (or if overwrite=True), uploads and versions it.

        Parameters
        ----------
        label : str, default "production"
            Target deployment label in Langfuse.
        overwrite : bool, default False
            Whether to force creating a new version even if the prompt already exists.
        tags : list of str, optional
            Tags to associate with the prompts in Langfuse.

        Returns
        -------
        dict of str -> StructuredPromptBundle
            Dictionary of synced prompt bundles keyed by canonical prompt name.
        """
        synced: dict[str, StructuredPromptBundle] = {}
        client = self.client

        default_names = [
            "ner_extraction",
            "entity_linking",
            "global_relation",
            "entity_synthesis",
            "adu_segmentation",
            "acc_classification",
            "arc_classification",
            "decision_epistemic_relevance",
            "decision_boundary",
            "decision_pair_gating",
        ]

        create_prompt_fn = (
            _read_attr(client, lambda c: c.create_prompt)
            if client is not None
            else None
        )
        if not callable(create_prompt_fn):
            warnings.warn(
                "Langfuse client is not initialized; cannot sync default prompts to Langfuse.",
                UserWarning,
                stacklevel=2,
            )
            return {
                name: self.fallback.get_bundle(name, label) for name in default_names
            }

        for name in default_names:
            default_bundle = self.fallback.get_bundle(name, label)
            if not overwrite:
                existing = None
                try:
                    get_prompt_fn = _read_attr(client, lambda c: c.get_prompt)
                    if callable(get_prompt_fn):
                        existing = get_prompt_fn(name=name, label=label)
                except Exception:  # noqa: BLE001 baseline
                    existing = None

                if existing is not None:
                    synced[name] = self.get_bundle(name, label)
                    continue

            logger.info(
                "Uploading default prompt bundle %r to Langfuse (label=%r)...",
                name,
                label,
            )
            synced[name] = self.create_bundle(
                name=name,
                bundle=default_bundle,
                label=label,
                tags=tags,
                commit_message=f"Initial default bundle for {name} from Episteme baseline",
            )

        return synced

    def _extract_template_text(self, prompt_obj: Any) -> str | None:
        """Extract plain string template from a Langfuse prompt object."""
        if prompt_obj is None:
            return None

        text: str | None = None
        has_prompt_attr = True
        try:
            prompt_val = prompt_obj.prompt
        except AttributeError:
            has_prompt_attr = False
            prompt_val = None

        if has_prompt_attr:
            if isinstance(prompt_val, str):
                text = prompt_val
            elif isinstance(prompt_val, list):
                # Chat prompt: combine content of messages
                parts = []
                for msg in prompt_val:
                    if isinstance(msg, dict) and "content" in msg:
                        parts.append(str(msg["content"]))
                    else:
                        msg_content = _read_attr(msg, lambda m: m.content)
                        if msg_content is not None:
                            parts.append(str(msg_content))
                text = "\n\n".join(parts) if parts else str(prompt_val)
            else:
                text = str(prompt_val)
        elif callable(_read_attr(prompt_obj, lambda p: p.compile)):
            # TextPromptClient
            try:
                langchain_fn = _read_attr(prompt_obj, lambda p: p.get_langchain_prompt)
                text = langchain_fn() if callable(langchain_fn) else str(prompt_obj)
            except Exception:  # noqa: BLE001 baseline
                text = str(prompt_obj)

        if text is not None and self.convert_mustache:
            text = _mustache_to_python_format(text)

        return text

    def get_bundle(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> StructuredPromptBundle:
        """Retrieve a structured prompt bundle from Langfuse with fallback.

        Attempts to fetch the primary prompt bundle, as well as multi-pass companion
        prompts (e.g. ``<name>_reasoning``, ``<name>_format``, ``<name>_gleaning``)
        if registered in Langfuse. If missing and ``auto_create_missing`` is True,
        creates the default bundle in Langfuse.

        Parameters
        ----------
        prompt_name : str
            Canonical prompt name.
        label_or_version : str or int, default "production"
            Version number or deployment label.

        Returns
        -------
        StructuredPromptBundle
            Resolved bundle with Langfuse metadata.
        """
        direct_obj = self._fetch_langfuse_prompt(prompt_name, label_or_version)
        if direct_obj is None:
            # Check if auto-create is enabled and we have a valid client
            if (
                self.auto_create_missing
                and self.client is not None
                and callable(_read_attr(self.client, lambda c: c.create_prompt))
                and isinstance(label_or_version, str)
            ):
                try:
                    fallback_bundle = self.fallback.get_bundle(
                        prompt_name, label_or_version
                    )
                    logger.info(
                        "Auto-creating missing prompt bundle %r in Langfuse...",
                        prompt_name,
                    )
                    created = self.create_bundle(
                        prompt_name, fallback_bundle, label=label_or_version
                    )
                    if created.provider == "langfuse":
                        return created
                except Exception as exc:  # noqa: BLE001 baseline
                    logger.warning(
                        "Failed to auto-create missing prompt in Langfuse: %s", exc
                    )

            # Fall back to delegate
            logger.debug(
                "Falling back to default provider for prompt bundle %r", prompt_name
            )
            return self.fallback.get_bundle(prompt_name, label_or_version)

        direct_text = self._extract_template_text(direct_obj)
        if not direct_text:
            return self.fallback.get_bundle(prompt_name, label_or_version)

        # Extract Langfuse metadata
        version = _read_attr(direct_obj, lambda o: o.version)
        name = _read_attr(direct_obj, lambda o: o.name, prompt_name)
        labels = _read_attr(direct_obj, lambda o: o.labels)
        active_label = (
            labels[0] if isinstance(labels, list) and labels else str(label_or_version)
        )
        metadata = _read_attr(direct_obj, lambda o: o.config, {}) or {}
        if not isinstance(metadata, dict):
            metadata = {"raw_config": metadata}

        # Check for multi-pass companions in Langfuse (e.g., ner_reasoning, decision)
        reasoning_text = self._extract_template_text(
            self._fetch_langfuse_prompt(f"{prompt_name}_reasoning", label_or_version)
        )
        format_text = self._extract_template_text(
            self._fetch_langfuse_prompt(f"{prompt_name}_format", label_or_version)
        )
        gleaning_text = self._extract_template_text(
            self._fetch_langfuse_prompt(f"{prompt_name}_gleaning", label_or_version)
        )
        decision_text = self._extract_template_text(
            self._fetch_langfuse_prompt(f"{prompt_name}_decision", label_or_version)
        )
        decision_criteria = (
            metadata.get("decision_criteria") if isinstance(metadata, dict) else None
        )

        # If companion templates are not in Langfuse, inspect if fallback provides them
        if (
            not reasoning_text
            or not format_text
            or not decision_text
            or not decision_criteria
        ):
            try:
                fallback_bundle = self.fallback.get_bundle(
                    prompt_name, label_or_version
                )
                if not reasoning_text:
                    reasoning_text = fallback_bundle.reasoning_template
                if not format_text:
                    format_text = fallback_bundle.format_template
                if not gleaning_text:
                    gleaning_text = fallback_bundle.gleaning_template
                if not decision_text:
                    decision_text = fallback_bundle.decision_template
                if not decision_criteria:
                    decision_criteria = fallback_bundle.decision_criteria
            except Exception:  # noqa: BLE001, S110 baseline
                pass

        return StructuredPromptBundle(
            direct_template=direct_text,
            reasoning_template=reasoning_text,
            format_template=format_text,
            gleaning_template=gleaning_text,
            decision_template=decision_text,
            decision_criteria=decision_criteria,
            name=name,
            version=version,
            label=active_label,
            provider="langfuse",
            metadata=metadata,
        )

    def get_template(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> str:
        """Retrieve direct template string from Langfuse with fallback."""
        bundle = self.get_bundle(prompt_name, label_or_version)
        return bundle.direct_template

    def populate_config(
        self,
        config: PipelineConfig,
        label_or_version: str | int = "production",
        sync_defaults: bool = True,
    ) -> PipelineConfig:
        """Populate all phase prompts on a PipelineConfig from Langfuse.

        Parameters
        ----------
        config : PipelineConfig
            Target configuration instance.
        label_or_version : str or int, default "production"
            Target deployment label or version identifier.
        sync_defaults : bool, default True
            Whether to ensure all default prompt bundles are created and versioned
            in Langfuse if not already present.

        Returns
        -------
        PipelineConfig
            Populated configuration instance.
        """
        if sync_defaults and isinstance(label_or_version, str):
            self.sync_defaults_to_langfuse(label=label_or_version)

        return _populate_pipeline_prompts(self, config, label_or_version)


class FilePromptProvider:
    """Prompt provider loading prompt bundles from JSON or YAML files on disk.

    Parameters
    ----------
    prompts_dir : str or Path
        Directory containing prompt JSON or YAML definition files.
    fallback : PromptProvider, optional
        Fallback provider for missing prompt files. Defaults to ``DefaultPromptProvider``.
    """

    def __init__(
        self,
        prompts_dir: str | Path,
        fallback: PromptProvider | None = None,
    ) -> None:
        self.prompts_dir = Path(prompts_dir)
        self.fallback: PromptProvider = fallback or DefaultPromptProvider()

    def get_bundle(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> StructuredPromptBundle:
        """Load structured prompt bundle from JSON file."""
        candidates = [
            self.prompts_dir / f"{prompt_name}.json",
            self.prompts_dir / f"{prompt_name}_{label_or_version}.json",
        ]
        for path in candidates:
            if path.exists() and path.is_file():
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    payload.setdefault("name", prompt_name)
                    payload.setdefault("provider", "file")
                    payload.setdefault("label", str(label_or_version))
                    return StructuredPromptBundle.model_validate(payload)
                except Exception as exc:  # noqa: BLE001 baseline
                    logger.warning(
                        "Failed to load prompt bundle from %s: %s", path, exc
                    )

        return self.fallback.get_bundle(prompt_name, label_or_version)

    def get_template(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> str:
        """Retrieve direct template string from file or fallback."""
        bundle = self.get_bundle(prompt_name, label_or_version)
        return bundle.direct_template

    def populate_config(
        self, config: PipelineConfig, label_or_version: str | int = "production"
    ) -> PipelineConfig:
        """Populate PipelineConfig prompts from file definitions."""
        return _populate_pipeline_prompts(self, config, label_or_version)


_ADAPTED_BUNDLE_NAMES: frozenset[str] = frozenset(
    {
        "ner_extraction",
        "global_relation",
        "adu_segmentation",
        "acc_classification",
        "arc_classification",
    }
)
_INPUT_SECTION_MARKERS: tuple[str, ...] = (
    "### Input Text",
    "### Entity A",
    "### Component A",
    "{chunk_text}",
    "{tagged_text}",
)


def _escape_format_braces(text: str) -> str:
    """Escape literal braces so injected framing/exemplars survive ``str.format``."""
    return text.replace("{", "{{").replace("}", "}}")


def _render_few_shot_block(exemplars: Sequence[FewShotExemplar]) -> str:
    """Format validated train/dev few-shot exemplars deterministically."""
    lines = ["Few-Shot Examples:"]
    for idx, exemplar in enumerate(exemplars, start=1):
        serialized = json.dumps(
            {"input": exemplar.input_text, "output": exemplar.expected_output},
            sort_keys=True,
            ensure_ascii=False,
        )
        lines.append(f"Example {idx}:\n{serialized}")
    return "\n\n".join(lines)


def _inject_framing_and_few_shots(
    template: str,
    *,
    task_framing: str | None,
    few_shot_exemplars: Sequence[FewShotExemplar],
) -> str:
    """Inject optional task framing and few-shot exemplars before input sections.

    Parameters
    ----------
    template : str
        Base extraction or classification prompt template.
    task_framing : str or None
        Optional per-benchmark task-framing instructions prepended to the prompt.
    few_shot_exemplars : Sequence of FewShotExemplar
        Validated train/dev exemplars inserted prior to the target input section.

    Returns
    -------
    str
        Adapted template with format braces escaped so ``str.format(**kwargs)``
        remains safe.
    """
    clean_framing = (
        task_framing.strip()
        if isinstance(task_framing, str) and task_framing.strip()
        else None
    )
    if clean_framing is None and not few_shot_exemplars:
        return template

    body = template.rstrip()
    if few_shot_exemplars:
        escaped_fs = _escape_format_braces(_render_few_shot_block(few_shot_exemplars))
        insert_pos: int | None = None
        for marker in _INPUT_SECTION_MARKERS:
            pos = body.find(marker)
            if pos != -1:
                insert_pos = pos
                break
        if insert_pos is not None:
            before = body[:insert_pos].rstrip()
            after = body[insert_pos:].lstrip("\n")
            parts = [p for p in (before, escaped_fs, after) if p]
            body = "\n\n".join(parts)
        else:
            body = f"{body}\n\n{escaped_fs}"

    if clean_framing is not None:
        return f"Task Framing:\n{_escape_format_braces(clean_framing)}\n\n{body}\n"
    return f"{body}\n"


class YamlBundlePromptProvider:
    """Prompt provider loading a multi-bundle YAML prompt manifest.

    Reads YAML files matching the structure of
    ``benchmarks/shared/prompts_domain_neutral.yaml`` (top-level ``profile_name``,
    ``version``, ``prompt_regime``, ``bundle_fingerprint``, ``defaults``,
    optional adaptation fields such as ``episteme_task_framing``, and
    ``bundles`` mapping prompt names to :class:`StructuredPromptBundle` payloads).

    Omitted companion templates (``reasoning_template``, ``format_template``,
    ``gleaning_template``, ``decision_template``) are inherited from
    ``fallback`` so partial YAML overrides do not disable multi-pass reasoning,
    gleaning, or System-1 decision questions. An explicit
    ``decision_criteria: null`` in YAML is preserved verbatim so schema-driven
    classifiers keep deriving rubrics from ``SchemaConfig``.

    Parameters
    ----------
    bundle_path : str or Path
        Filesystem path to the multi-bundle YAML file.
    fallback : PromptProvider or None, optional
        Fallback provider used for prompt names and omitted companion fields.
        Defaults to :class:`DomainNeutralPromptProvider`.
    episteme_task_framing : str or None, optional
        Optional override for top-level ``episteme_task_framing`` injected into
        extraction/classification prompts.
    few_shot_exemplars : Sequence of FewShotExemplar or None, optional
        Optional validated train/dev few-shot exemplars injected prior to the
        target input section of extraction/classification prompts.

    Raises
    ------
    FileNotFoundError
        If ``bundle_path`` does not exist.
    ImportError
        If ``PyYAML`` is not installed.
    TypeError
        If the YAML root is not a mapping containing a ``bundles`` mapping.
    ValueError
        If a declared ``bundle_fingerprint`` does not match the loaded content
        or top-level adaptation fields.
    """

    def __init__(
        self,
        bundle_path: str | Path,
        fallback: PromptProvider | None = None,
        *,
        episteme_task_framing: str | None = None,
        few_shot_exemplars: Sequence[FewShotExemplar] | None = None,
    ) -> None:
        """Load and validate a multi-bundle YAML prompt file."""
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover - optional dep guard
            raise ImportError(
                "YamlBundlePromptProvider requires PyYAML ('pyyaml')."
            ) from exc

        self.bundle_path = Path(bundle_path)
        if not self.bundle_path.is_file():
            raise FileNotFoundError(
                f"YAML prompt bundle file not found: {self.bundle_path}"
            )
        raw = yaml.safe_load(self.bundle_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise TypeError(
                f"Expected YAML mapping in {self.bundle_path}, got {type(raw).__name__}."
            )
        bundles_raw = raw.get("bundles")
        if not isinstance(bundles_raw, dict):
            raise TypeError(
                f"YAML prompt bundle {self.bundle_path} must define a 'bundles' mapping."
            )

        def _opt_str(key: str) -> str | None:
            """Return stripped string value for ``key`` from ``raw``, or ``None``."""
            val = raw.get(key)
            if val is None:
                return None
            text = str(val).strip()
            return text or None

        self.profile_name: str = str(raw.get("profile_name") or self.bundle_path.stem)
        self.version: str = str(raw.get("version") or "1.0.0")
        self.prompt_regime: str | None = (
            str(raw["prompt_regime"]) if raw.get("prompt_regime") is not None else None
        )
        self.defaults: dict[str, Any] = (
            dict(raw["defaults"]) if isinstance(raw.get("defaults"), dict) else {}
        )
        self._yaml_episteme_task_framing: str | None = _opt_str("episteme_task_framing")
        self._yaml_baseline_task_framing: str | None = _opt_str("baseline_task_framing")
        self._yaml_baseline_prompt_template: str | None = _opt_str(
            "baseline_prompt_template"
        )
        self._yaml_baseline_openie_prompt_template: str | None = _opt_str(
            "baseline_openie_prompt_template"
        )
        explicit_framing = (
            episteme_task_framing.strip()
            if isinstance(episteme_task_framing, str) and episteme_task_framing.strip()
            else None
        )
        self.episteme_task_framing: str | None = (
            explicit_framing
            if explicit_framing is not None
            else self._yaml_episteme_task_framing
        )
        self.few_shot_exemplars: tuple[FewShotExemplar, ...] = tuple(
            few_shot_exemplars or ()
        )
        self.fallback: PromptProvider = fallback or DomainNeutralPromptProvider()
        self._raw_bundles: dict[str, StructuredPromptBundle] = {}
        self._bundles: dict[str, StructuredPromptBundle] = {}

        for prompt_name, payload in bundles_raw.items():
            if not isinstance(payload, dict):
                continue
            pname = str(prompt_name)
            merged = dict(payload)
            merged.setdefault("name", pname)
            merged.setdefault("provider", "yaml_bundle")
            merged.setdefault("version", self.version)
            merged.setdefault("label", self.profile_name)
            raw_bundle = StructuredPromptBundle.model_validate(merged)
            self._raw_bundles[pname] = raw_bundle

            effective_updates: dict[str, Any] = {}
            try:
                fb_bundle = self.fallback.get_bundle(pname)
            except KeyError:
                fb_bundle = None
            if fb_bundle is not None:
                if (
                    raw_bundle.reasoning_template is None
                    and fb_bundle.reasoning_template is not None
                ):
                    effective_updates["reasoning_template"] = (
                        fb_bundle.reasoning_template
                    )
                if (
                    raw_bundle.format_template is None
                    and fb_bundle.format_template is not None
                ):
                    effective_updates["format_template"] = fb_bundle.format_template
                if (
                    raw_bundle.gleaning_template is None
                    and fb_bundle.gleaning_template is not None
                ):
                    effective_updates["gleaning_template"] = fb_bundle.gleaning_template
                if (
                    raw_bundle.decision_template is None
                    and fb_bundle.decision_template is not None
                ):
                    effective_updates["decision_template"] = fb_bundle.decision_template
                if (
                    "decision_criteria" not in payload
                    and fb_bundle.decision_criteria is not None
                ):
                    effective_updates["decision_criteria"] = fb_bundle.decision_criteria

            effective_bundle = (
                raw_bundle.model_copy(update=effective_updates)
                if effective_updates
                else raw_bundle
            )
            if pname in _ADAPTED_BUNDLE_NAMES and (
                self.episteme_task_framing is not None or self.few_shot_exemplars
            ):
                adapt_updates: dict[str, Any] = {
                    "direct_template": _inject_framing_and_few_shots(
                        effective_bundle.direct_template,
                        task_framing=self.episteme_task_framing,
                        few_shot_exemplars=self.few_shot_exemplars,
                    )
                }
                if effective_bundle.reasoning_template is not None:
                    adapt_updates["reasoning_template"] = _inject_framing_and_few_shots(
                        effective_bundle.reasoning_template,
                        task_framing=self.episteme_task_framing,
                        few_shot_exemplars=self.few_shot_exemplars,
                    )
                effective_bundle = effective_bundle.model_copy(update=adapt_updates)
            self._bundles[pname] = effective_bundle

        has_yaml_adaptation = any(
            val is not None
            for val in (
                self._yaml_episteme_task_framing,
                self._yaml_baseline_task_framing,
                self._yaml_baseline_prompt_template,
                self._yaml_baseline_openie_prompt_template,
            )
        )
        computed_fp = stable_fingerprint(self._content_fingerprint_payload())
        declared_raw = raw.get("bundle_fingerprint")
        if declared_raw:
            declared_fp = str(declared_raw).strip()
            valid_fps = {computed_fp}
            if (
                self.profile_name == DOMAIN_NEUTRAL_PROFILE_NAME
                and not has_yaml_adaptation
            ):
                valid_fps.add(self._domain_neutral_compat_fingerprint())
            if declared_fp not in valid_fps:
                raise ValueError(
                    f"YAML prompt bundle {self.bundle_path} declared bundle_fingerprint "
                    f"{declared_fp!r} does not match loaded templates/defaults/adaptation."
                )
            self._bundle_fingerprint = declared_fp
        else:
            self._bundle_fingerprint = computed_fp

    def _content_fingerprint_payload(self) -> dict[str, Any]:
        """Build deterministic payload covering YAML bundles, defaults, and adaptation."""
        payload: dict[str, Any] = {
            "class": self.__class__.__name__,
            "profile_name": self.profile_name,
            "version": self.version,
            "prompt_regime": self.prompt_regime,
            "defaults": dict(sorted(self.defaults.items())),
            "bundles": {
                name: stable_fingerprint(bundle.fingerprint())
                for name, bundle in sorted(self._raw_bundles.items())
            },
        }
        if any(
            val is not None
            for val in (
                self._yaml_episteme_task_framing,
                self._yaml_baseline_task_framing,
                self._yaml_baseline_prompt_template,
                self._yaml_baseline_openie_prompt_template,
            )
        ):
            payload["adaptation"] = {
                "episteme_task_framing": self._yaml_episteme_task_framing,
                "baseline_task_framing": self._yaml_baseline_task_framing,
                "baseline_prompt_template": self._yaml_baseline_prompt_template,
                "baseline_openie_prompt_template": self._yaml_baseline_openie_prompt_template,
            }
        return payload

    def _domain_neutral_compat_fingerprint(self) -> str:
        """Compute canonical :class:`DomainNeutralPromptProvider` parity digest."""
        return stable_fingerprint(
            {
                "class": "DomainNeutralPromptProvider",
                "profile_name": self.profile_name,
                "version": self.version,
                "bundles": {
                    name: stable_fingerprint(
                        bundle.model_copy(
                            update={
                                "provider": DOMAIN_NEUTRAL_PROFILE_NAME,
                                "label": "frozen",
                            }
                        ).fingerprint()
                    )
                    for name, bundle in sorted(self._raw_bundles.items())
                },
            }
        )

    def bundle_fingerprint(self) -> str:
        """Return the verified aggregate SHA-256 hex digest for this YAML bundle.

        Returns
        -------
        str
            64-character lowercase hexadecimal SHA-256 digest matching
            :meth:`DomainNeutralPromptProvider.bundle_fingerprint` for the
            canonical domain-neutral profile.
        """
        return self._bundle_fingerprint

    def governance_fingerprint(self) -> str:
        """Return the SHA-256 governance digest matching ``resolve_prompt_governance``.

        Returns
        -------
        str
            64-character lowercase hexadecimal SHA-256 digest incorporating
            ``bundle_fingerprint()``, ``episteme_task_framing``, and
            ``few_shot_exemplars``.
        """
        return compute_episteme_prompt_fp(
            bundle_fp=self.bundle_fingerprint(),
            task_framing=self.episteme_task_framing,
            few_shots=self.few_shot_exemplars,
        )

    def has_adaptation_overrides(self) -> bool:
        """Return whether the YAML manifest declares top-level framing or baseline overrides."""
        return any(
            val is not None
            for val in (
                self._yaml_episteme_task_framing,
                self._yaml_baseline_task_framing,
                self._yaml_baseline_prompt_template,
                self._yaml_baseline_openie_prompt_template,
            )
        )

    def get_bundle(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> StructuredPromptBundle:
        """Return the loaded :class:`StructuredPromptBundle` or fall back."""
        bundle = self._bundles.get(prompt_name)
        if bundle is not None:
            return bundle
        return self.fallback.get_bundle(prompt_name, label_or_version)

    def get_template(
        self, prompt_name: str, label_or_version: str | int = "production"
    ) -> str:
        """Retrieve ``direct_template`` for ``prompt_name``."""
        return self.get_bundle(prompt_name, label_or_version).direct_template

    def bundle_names(self) -> tuple[str, ...]:
        """Return sorted prompt names loaded from the YAML manifest."""
        return tuple(sorted(self._bundles.keys()))

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint metadata for this YAML prompt bundle."""
        payload: dict[str, Any] = {
            "provider": "yaml_bundle",
            "profile_name": self.profile_name,
            "version": self.version,
            "prompt_regime": self.prompt_regime,
            "bundle_fingerprint": self.bundle_fingerprint(),
            "defaults": dict(sorted(self.defaults.items())),
            "bundles": {
                name: stable_fingerprint(bundle.fingerprint())
                for name, bundle in sorted(self._bundles.items())
            },
            "bundle_count": len(self._bundles),
        }
        if self.episteme_task_framing is not None or self.few_shot_exemplars:
            payload["governance_fingerprint"] = self.governance_fingerprint()
            payload["episteme_task_framing"] = self.episteme_task_framing
            payload["few_shot_doc_ids"] = sorted(
                {e.doc_id for e in self.few_shot_exemplars}
            )
        return payload

    def populate_config(
        self, config: PipelineConfig, label_or_version: str | int = "production"
    ) -> PipelineConfig:
        """Populate :class:`PipelineConfig` prompts and YAML default flags.

        Applies ``defaults`` declared in the YAML manifest (e.g., disabling
        philosophical relevance gating and Schurz epistemic fields for the
        canonical domain-neutral profile).

        Parameters
        ----------
        config : PipelineConfig
            Target pipeline configuration instance.
        label_or_version : str or int, default "production"
            Prompt label attached to populated bundles.

        Returns
        -------
        PipelineConfig
            Populated configuration instance.
        """
        _populate_pipeline_prompts(self, config, label_or_version)
        if "enable_epistemic_relevance_gating" in self.defaults:
            config.phase1.enable_epistemic_relevance_gating = bool(
                self.defaults["enable_epistemic_relevance_gating"]
            )
        if "relevance_gating_scope" in self.defaults:
            config.phase1.relevance_gating_scope = self.defaults[
                "relevance_gating_scope"
            ]
        if "decision_epistemic_relevance" in self._bundles:
            config.phase1.epistemic_relevance_prompts = self.get_bundle(
                "decision_epistemic_relevance", label_or_version
            )
        if "include_schurz_epistemic_fields" in self.defaults:
            config.phase4.include_schurz_epistemic_fields = bool(
                self.defaults["include_schurz_epistemic_fields"]
            )
        return config
