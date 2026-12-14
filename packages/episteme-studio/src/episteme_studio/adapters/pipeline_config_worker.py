"""Configuration adapter wrapping PipelineConfig serialization and phase fingerprinting."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from episteme_contracts.fingerprint import stable_fingerprint
from episteme_contracts.protocols.decision import DecisionEngine
from pydantic import BaseModel, ValidationError

from episteme_studio.adapters.config_adapter import PHASE_INDEX_TO_STAGE_KEY
from episteme_studio.domain.config import PromptResolveResponse, ResolvedPromptItem
from episteme_studio.domain.engine import DecisionEngineSettings
from episteme_studio.domain.errors import InvalidConfigPatchError
from episteme_studio.settings import get_env_var

if TYPE_CHECKING:
    from episteme_pipeline.config import PipelineConfig


class LivePipelineConfigAdapter:
    """Use the pipeline model for live configuration and validation."""

    @staticmethod
    def schema() -> dict[str, Any]:
        """Return the current pipeline JSON Schema with canonical stage grouping."""

        from episteme_pipeline.config import pipeline_config_json_schema

        return pipeline_config_json_schema()

    @staticmethod
    def validate_snapshot(data: dict[str, Any]) -> PipelineConfig:
        """Validate persisted configuration values against the live pipeline model."""

        from episteme_pipeline.config import PipelineConfig

        return PipelineConfig.model_validate(data)

    @staticmethod
    def fingerprint_inputs(
        source_paths: list[str], bib_paths: list[str], structural_anchor: Any
    ) -> str:
        """Compute the same source and anchor fingerprint as the pipeline runtime."""

        from episteme_pipeline.runs.fingerprints import (
            fingerprint_existing_sources,
            fingerprint_structural_anchor,
        )

        source = fingerprint_existing_sources(source_paths, bib_paths)
        anchor = fingerprint_structural_anchor(structural_anchor)
        if anchor is None:
            return source
        return stable_fingerprint({"source": source, "anchor": anchor})

    @staticmethod
    def get_config_from_env(**overrides: Any) -> PipelineConfig:
        """Create a PipelineConfig resolved from environment and overrides.

        Parameters
        ----------
        overrides : Any
            Keyword overrides to apply on top of environment values.

        Returns
        -------
        PipelineConfig
            Resolved pipeline configuration.
        """

        from episteme_pipeline.config import PipelineConfig

        return PipelineConfig.from_env(**overrides)

    @staticmethod
    def compute_phase_fingerprints(config: BaseModel) -> dict[int, str]:
        """Compute configuration fingerprints for all sequential phases.

        Parameters
        ----------
        config : PipelineConfig
            Pipeline configuration instance to fingerprint.

        Returns
        -------
        dict of int to str
            Mapping from phase ordinal (1-8) to SHA-256 fingerprint string.
        """

        from episteme_pipeline.config import PipelineConfig
        from episteme_pipeline.runs.fingerprints import fingerprint_phase_config

        fingerprints: dict[int, str] = {}
        for ordinal, stage_key in PHASE_INDEX_TO_STAGE_KEY.items():
            sub_config = cast(PipelineConfig, config).get_phase_config(stage_key)
            if sub_config is not None:
                fingerprints[ordinal] = fingerprint_phase_config(sub_config)
            else:
                fingerprints[ordinal] = ""
        return fingerprints

    @staticmethod
    def apply_patch(
        config: BaseModel,
        patch: dict[str, Any],
    ) -> PipelineConfig:
        """Apply dot-notation key overrides to a PipelineConfig instance.

        Parameters
        ----------
        config : PipelineConfig
            Base configuration instance.
        patch : dict of str to Any
            Dictionary of dot-delimited path updates.

        Returns
        -------
        PipelineConfig
            New PipelineConfig instance with validated updates applied.

        Raises
        ------
        InvalidConfigPatchError
            If a path is nonexistent or cannot be validated against schema models.
        """

        from episteme_pipeline.config import PipelineConfig

        raw_dict = config.model_dump(mode="python")

        for key_path, new_value in patch.items():
            parts = key_path.split(".")
            target: Any = raw_dict
            for i, part in enumerate(parts[:-1]):
                if not isinstance(target, dict) or part not in target:
                    raise InvalidConfigPatchError(
                        f"Unknown configuration path '{key_path}' (invalid segment '{part}')."
                    )
                if (
                    part == "decision_engine"
                    and target.get(part) is None
                    or part == "phase_gates"
                    and target.get(part) is None
                    or part == "modal_resolver"
                    and target.get(part) is None
                ):
                    target[part] = {}
                target = target[part]

            leaf = parts[-1]
            if not isinstance(target, dict) or (
                leaf not in target
                and "decision_engine" not in key_path
                and "modal_resolver" not in key_path
            ):
                raise InvalidConfigPatchError(
                    f"Unknown configuration path '{key_path}' (unknown property '{leaf}')."
                )
            target[leaf] = new_value

        try:
            return PipelineConfig(**raw_dict)
        except ValidationError as err:
            raise InvalidConfigPatchError(
                f"Configuration patch validation failed: {err}"
            ) from err

    @staticmethod
    def resolve_prompts(
        provider: str = "default",
        label_or_version: str | int = "production",
        prompts_dir: str | None = None,
        host: str | None = None,
        public_key: str | None = None,
        secret_key: str | None = None,
    ) -> PromptResolveResponse:
        """Resolve all structured prompt bundles via the specified provider.

        Parameters
        ----------
        provider : str, default "default"
            Target prompt provider ('default', 'langfuse', or 'file').
        label_or_version : str or int, default "production"
            Target deployment label (e.g. 'production', 'staging') or version.
        prompts_dir : str or None, optional
            Disk directory path if provider is 'file'.
        host : str or None, optional
            Custom Langfuse host URL.
        public_key : str or None, optional
            Custom Langfuse public key.
        secret_key : str or None, optional
            Custom Langfuse secret key.

        Returns
        -------
        PromptResolveResponse
            Dictionary of canonical prompt bundles with templates and version metadata.
        """

        from episteme_pipeline.prompts.providers import (
            DefaultPromptProvider,
            FilePromptProvider,
            LangfusePromptProvider,
        )

        prompt_names = [
            "ner_extraction",
            "entity_linking",
            "global_relation",
            "entity_synthesis",
            "adu_segmentation",
            "acc_classification",
            "arc_classification",
        ]

        warning: str | None = None
        active_provider = provider.lower()

        if active_provider == "langfuse":
            try:
                lf_client = None
                if public_key and secret_key:
                    from langfuse import Langfuse

                    active_host = (
                        host
                        or get_env_var("EPISTEME_STUDIO_LANGFUSE_HOST")
                        or get_env_var("LANGFUSE_HOST")
                        or get_env_var("LANGFUSE_BASE_URL")
                        or "http://localhost:3000"
                    )
                    lf_client = Langfuse(
                        public_key=public_key, secret_key=secret_key, host=active_host
                    )
                lf_provider = LangfusePromptProvider(
                    client=lf_client, auto_create_missing=False
                )
                # Test connectivity
                if lf_provider.client is None:
                    warning = "Langfuse client unconfigured or unreachable; fell back to default prompt templates."
                    active_provider = "default"
                    provider_instance = DefaultPromptProvider()
                else:
                    provider_instance = lf_provider
            except Exception as exc:  # noqa: BLE001 baseline
                warning = f"Langfuse connection failed: {exc}; fell back to default prompt templates."
                active_provider = "default"
                provider_instance = DefaultPromptProvider()
        elif active_provider == "file" and prompts_dir:
            provider_instance = FilePromptProvider(prompts_dir=prompts_dir)
        else:
            active_provider = "default"
            provider_instance = DefaultPromptProvider()

        bundles: dict[str, ResolvedPromptItem] = {}
        for name in prompt_names:
            try:
                bundle = provider_instance.get_bundle(name, label_or_version)
                bundles[name] = ResolvedPromptItem(
                    name=bundle.name,
                    version=bundle.version,
                    label=bundle.label,
                    provider=bundle.provider,
                    direct_template=bundle.direct_template,
                    reasoning_template=bundle.reasoning_template,
                    format_template=bundle.format_template,
                    gleaning_template=bundle.gleaning_template,
                    metadata=bundle.metadata or {},
                )
            except Exception:  # noqa: BLE001 baseline
                # Fallback to default bundle for this specific prompt
                def_bundle = DefaultPromptProvider().get_bundle(name)
                bundles[name] = ResolvedPromptItem(
                    name=def_bundle.name,
                    version=def_bundle.version,
                    label=str(label_or_version),
                    provider="default",
                    direct_template=def_bundle.direct_template,
                    reasoning_template=def_bundle.reasoning_template,
                    format_template=def_bundle.format_template,
                    gleaning_template=def_bundle.gleaning_template,
                    metadata=def_bundle.metadata or {},
                )
                if not warning:
                    warning = f"Failed to resolve {name!r} from {provider}; fell back to default."

        return PromptResolveResponse(
            provider=active_provider,
            label_or_version=str(label_or_version),
            bundles=bundles,
            warning=warning,
        )


def resolve_live_decision_engine(
    settings: DecisionEngineSettings,
) -> DecisionEngine | None:
    """Resolve an optionally installed decision backend on first use."""
    from episteme_pipeline.decision.jev_client import resolve_decision_engine

    return resolve_decision_engine(settings)
