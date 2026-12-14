"""Port for live pipeline configuration, validation, and prompt resolution."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel

from episteme_studio.domain.config import PromptResolveResponse


class PipelineConfigPort(Protocol):
    """Optional pipeline-model operations used by Studio configuration flows."""

    def schema(self) -> dict[str, Any]:
        """Return the live pipeline JSON Schema."""
        ...

    def validate_snapshot(self, data: dict[str, Any]) -> BaseModel:
        """Validate configuration values read from a run manifest."""
        ...

    def get_config_from_env(self) -> BaseModel:
        """Resolve a configuration from the current environment."""
        ...

    def apply_patch(self, config: BaseModel, patch: dict[str, Any]) -> BaseModel:
        """Validate and apply a dot-path patch to a configuration."""
        ...

    def compute_phase_fingerprints(self, config: BaseModel) -> dict[int, str]:
        """Compute pipeline stage cache keys."""
        ...

    def fingerprint_inputs(
        self, source_paths: list[str], bib_paths: list[str], structural_anchor: Any
    ) -> str:
        """Compute the pipeline fingerprint for input paths and an optional anchor."""
        ...

    def resolve_prompts(
        self,
        provider: str,
        label_or_version: str | int,
        prompts_dir: str | None,
        host: str | None,
        public_key: str | None,
        secret_key: str | None,
    ) -> PromptResolveResponse:
        """Resolve prompt templates through a configured provider."""
        ...
