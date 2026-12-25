"""Declarative benchmark execution protocol schema and academic guardrails (ISSUE-181).

Validates reproducible Phase 1 (Knowledge Graph, Stages 1–5), Phase 2
(Argument Graph, Stages 1–7), and Phase 3 (Theory-Net / Graph-QA / STNB,
Stages 1–8) ``benchmark.yaml`` specifications purely within ``episteme-eval``
core (zero ``episteme_pipeline`` imports).

Enforces:
- Full-split discipline (rejecting ``limit`` truncation in ``publication`` mode).
- Explicit ``prompt_regime``, Tier-1 baseline parity, and pre-flight
  ``prompt_lock.json`` / test-split leakage validation via
  :func:`~episteme_eval.orchestration.prompt_governance.resolve_prompt_governance`.
- Mandatory Argument Mining dual-regime declarations (``end_to_end`` +
  ``oracle_adu``) for Phase-2 argument benchmarks (``Arg-Microtexts``, ``AbstRCT``).
- Explicit regime separation isolating ``supervised_upper_bound`` references
  from same-regime statistical winner tables.
- Backbone diversity (``>= 2`` distinct backbones) and multi-seed stability
  (``k >= 3`` distinct seeds) checks for ``publication`` manifests.
- Low-power guardrail (``N < 20``) framing for Tier-3 STNB case-study suites.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    PromptLockManifest,
    PromptRegime,
)
from episteme_contracts.fingerprint import stable_fingerprint
from pydantic import BaseModel, ConfigDict, Field, model_validator

from episteme_eval.orchestration.prompt_governance import (
    load_prompt_lock,
    resolve_prompt_governance,
)

ExecutionPhase = Literal["phase1_kg", "phase2_argument_graph", "phase3_theorynet"]
ProtocolMode = Literal["publication", "dev", "smoke"]
ComparatorKind = Literal[
    "pipeline",
    "tier0_floor",
    "tier1_baseline",
    "stage_ablation",
    "external_llm",
    "supervised_reference",
]
ComparatorRegime = Literal[
    "same_regime",
    "zero_tuning_schema_only",
    "dev_adapted_prompt",
    "tier0_floor",
    "stage_ablation",
    "external_llm",
    "supervised_upper_bound",
]
ArgumentMiningRegime = Literal["end_to_end", "oracle_adu"]
DatasetType = Literal[
    "redocred",
    "text2kgbench",
    "kelm_sub",
    "scierc",
    "arg_microtexts",
    "abstrct",
    "scifact",
    "qasper",
    "musique",
    "stnb",
]
PipelineFactoryName = Literal[
    "build_kg_benchmark_pipeline",
    "build_argument_benchmark_pipeline",
    "build_theorynet_benchmark_pipeline",
]

_DUAL_REGIME_REQUIRED_DATASETS = frozenset({"arg_microtexts", "abstrct"})


class DatasetSplitSpec(BaseModel):
    """Explicit train/dev/test/OOD split boundaries for a benchmark suite.

    Attributes
    ----------
    train_path : str or None, optional
        Optional path to the training split.
    dev_path : str or None, optional
        Optional path to the development/validation split used for prompt or
        threshold tuning.
    test_path : str
        Path to the held-out evaluation/test split.
    ood_splits : dict of str to str, optional
        Optional out-of-domain evaluation splits (e.g., ``glaucoma_test``,
        ``mixed_test``, ``kelm_sub``).
    tuning_allowed_splits : tuple of {"train", "dev"}, default ("train", "dev")
        Splits permitted for ``dev_adapted_prompt`` tuning and calibration.
    test_disjoint_required : bool, default True
        Whether tuning/few-shot IDs must be strictly disjoint from test IDs.
    limit : int or None, optional
        Optional document cap (must be ``None`` in ``publication`` mode).
    """

    model_config = ConfigDict(frozen=True)

    train_path: str | None = None
    dev_path: str | None = None
    test_path: str = Field(min_length=1)
    ood_splits: dict[str, str] = Field(default_factory=dict)
    tuning_allowed_splits: tuple[Literal["train", "dev"], ...] = ("train", "dev")
    test_disjoint_required: bool = True
    limit: int | None = None


class DatasetConfigSpec(BaseModel):
    """Dataset configuration block consistent with ``run_benchmark.py`` and ``datasets.yaml``.

    Attributes
    ----------
    dataset_type : DatasetType
        Adapter dispatch identifier.
    path : str
        Primary dataset path relative to ``benchmark.yaml`` or absolute.
    limit : int or None, optional
        Optional document cap; rejected in ``publication`` mode when non-``None``.
    granularity : {"entity", "mention"} or None, optional
        Active granularity mode (required for ``scierc``).
    granularity_modes : tuple of {"entity", "mention"}, optional
        All granularity modes declared for reporting (``scierc`` publication
        suites declare both ``entity`` and ``mention``).
    language : {"de", "en", "both"} or None, optional
        Optional language filter for multilingual corpora.
    languages : tuple of str, optional
        Languages covered by the benchmark suite.
    rel_info_path : str or None, optional
        Optional Re-DocRED ``rel_info.json`` mapping path.
    ontology_path : str or None, optional
        Optional Text2KGBench ontology JSON path.
    corpus_path : str or None, optional
        Optional SciFact ``corpus.jsonl`` path.
    manifest_dataset_key : str or None, optional
        Dataset key referencing ``benchmarks/shared/datasets.yaml``.
    splits : DatasetSplitSpec or None, optional
        Explicit split boundary specification.
    expected_min_documents : int or None, optional
        Expected minimum document cluster count (triggers low-power guardrail
        when ``< low_power_cluster_threshold``).
    """

    model_config = ConfigDict(frozen=True)

    dataset_type: DatasetType
    path: str = Field(min_length=1)
    limit: int | None = None
    granularity: Literal["entity", "mention"] | None = None
    granularity_modes: tuple[Literal["entity", "mention"], ...] = ()
    language: Literal["de", "en", "both"] | None = None
    languages: tuple[str, ...] = ()
    rel_info_path: str | None = None
    ontology_path: str | None = None
    corpus_path: str | None = None
    manifest_dataset_key: str | None = None
    splits: DatasetSplitSpec | None = None
    expected_min_documents: int | None = Field(default=None, ge=1)


class ComparatorSpec(BaseModel):
    """Entry in a benchmark comparator matrix enforcing explicit regime tagging.

    Attributes
    ----------
    system_id : str
        Unique comparator identifier within the benchmark suite.
    label : str
        Human-readable label for summary tables.
    kind : ComparatorKind
        Structural category (pipeline, Tier-0 floor, Tier-1 baseline, stage
        ablation, external LLM, or supervised reference).
    regime : ComparatorRegime, default "same_regime"
        Comparison regime tag. Supervised span-tagger SOTA MUST be tagged
        ``"supervised_upper_bound"``.
    is_baseline : bool, default True
        Whether this comparator serves as a reference baseline.
    include_in_statistical_winner_table : bool, default True
        Whether this comparator may enter same-regime statistical winner tables.
        Forbidden when ``regime == "supervised_upper_bound"``.
    implementation : str or None, optional
        Class/wrapper reference string (e.g., ``HeuristicClauseTripleFloor``).
    ablation_axis : str or None, optional
        Controlled ablation axis when ``kind == "stage_ablation"``.
    citation : str or None, optional
        Literature reference for external baselines or supervised upper bounds.
    notes : str or None, optional
        Optional notes clarifying comparison assumptions.
    """

    model_config = ConfigDict(frozen=True)

    system_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    kind: ComparatorKind
    regime: ComparatorRegime = "same_regime"
    is_baseline: bool = True
    include_in_statistical_winner_table: bool = True
    implementation: str | None = None
    ablation_axis: str | None = None
    citation: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_regime_separation(self) -> ComparatorSpec:
        """Prevent supervised upper bounds from entering same-regime winner tables."""
        if (
            self.kind == "supervised_reference"
            and self.regime != "supervised_upper_bound"
        ):
            raise ValueError(
                f"Comparator {self.system_id!r} with kind='supervised_reference' "
                f"must declare regime='supervised_upper_bound', got {self.regime!r}."
            )
        if (
            self.regime == "supervised_upper_bound"
            and self.include_in_statistical_winner_table
        ):
            raise ValueError(
                f"Comparator {self.system_id!r} tagged regime='supervised_upper_bound' "
                "cannot set include_in_statistical_winner_table=True."
            )
        return self


class ArgumentMiningDualRegimeSpec(BaseModel):
    """Dual-regime End-to-End + Oracle-ADU specification for Phase-2 AM benchmarks.

    Attributes
    ----------
    enabled : bool, default True
        Whether dual-regime execution is enabled.
    required_regimes : tuple of {"end_to_end", "oracle_adu"}, default ("end_to_end", "oracle_adu")
        Regimes required in reported results.
    oracle_injection_stage : str, default "argument_mining"
        Stage key where gold ADU spans are injected for Oracle-ADU evaluation.
    orchestrator : str, default "StageAblationOrchestrator.run_oracle_vs_compounded"
        Orchestrator entrypoint executing paired dual-regime runs.
    report_propagation_loss : bool, default True
        Whether segmentation error compounding (``oracle - end_to_end``) is reported.
    """

    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    required_regimes: tuple[ArgumentMiningRegime, ...] = ("end_to_end", "oracle_adu")
    oracle_injection_stage: str = "argument_mining"
    orchestrator: Literal[
        "StageAblationOrchestrator.run_oracle_vs_compounded",
        "PerDocumentBenchmarkRunner",
    ] = "StageAblationOrchestrator.run_oracle_vs_compounded"
    report_propagation_loss: bool = True

    @model_validator(mode="after")
    def _validate_both_regimes(self) -> ArgumentMiningDualRegimeSpec:
        """Require both ``end_to_end`` and ``oracle_adu`` when dual-regime is enabled."""
        if self.enabled and set(self.required_regimes) != {"end_to_end", "oracle_adu"}:
            raise ValueError(
                "ArgumentMiningDualRegimeSpec with enabled=True must declare both "
                f"'end_to_end' and 'oracle_adu', got {list(self.required_regimes)!r}."
            )
        return self


class BackboneSpec(BaseModel):
    """LLM backbone specification ensuring frontier + open-weights diversity."""

    model_config = ConfigDict(frozen=True)

    backbone_id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model_name: str = Field(min_length=1)
    family: Literal["frontier_api", "open_weights", "local_custom"]


class ExecutionGridSpec(BaseModel):
    """Multi-backbone, multi-seed, and statistical inference execution parameters."""

    model_config = ConfigDict(frozen=True)

    backbones: tuple[BackboneSpec, ...] = ()
    seeds: tuple[int, ...] = (42, 43, 44)
    bootstrap_resamples: int = Field(default=10_000, ge=100)
    randomization_permutations: int = Field(default=10_000, ge=100)
    confidence_level: float = Field(default=0.95, gt=0.0, lt=1.0)
    multiple_testing_correction: Literal["holm_bonferroni"] = "holm_bonferroni"
    low_power_cluster_threshold: int = Field(default=20, ge=2)
    strict_guardrails: bool = True


class DevAdaptedPromptPresetSpec(BaseModel):
    """Paired ``dev_adapted_prompt`` preset referencing suite-local prompt/few-shot files."""

    model_config = ConfigDict(frozen=True)

    prompt_regime: Literal["dev_adapted_prompt"] = "dev_adapted_prompt"
    prompt_bundle_path: str = "prompt_bundle.yaml"
    few_shots_path: str = "few_shots_dev.yaml"
    baseline_prompt_bundle_path: str | None = None
    prompt_lock_path: str = "prompt_lock.dev_adapted.json"
    tuning_split: Literal["train", "dev"] = "dev"
    require_tier1_baseline_parity: bool = True
    ablation_2x2_enabled: bool = True


class PipelineFactorySpec(BaseModel):
    """Canonical ``episteme_eval.pipelines`` factory binding for a benchmark suite."""

    model_config = ConfigDict(frozen=True)

    factory_name: PipelineFactoryName
    final_stage: str = Field(min_length=1)
    stages: tuple[int, ...] = Field(min_length=1)


class BenchmarkSuiteConfig(BaseModel):
    """Validated declarative ``benchmark.yaml`` protocol specification (ISSUE-181)."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    phase: ExecutionPhase
    protocol_mode: ProtocolMode = "publication"
    pipeline: PipelineFactorySpec
    dataset: DatasetConfigSpec
    manifest: BenchmarkRunManifestConfig
    prompt_lock_path: str | None = None
    dev_adapted_preset: DevAdaptedPromptPresetSpec | None = None
    dual_regime: ArgumentMiningDualRegimeSpec | None = None
    comparators: tuple[ComparatorSpec, ...] = ()
    execution: ExecutionGridSpec = Field(default_factory=ExecutionGridSpec)
    metrics: tuple[str, ...] = ()
    primary_metric_name: str | None = None
    bootstrap_resamples: int = Field(default=10_000, ge=100)
    seed: int = 42
    checkpoint_dir: str | None = None
    case_study_low_power_framing: bool = False
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_protocol_guardrails(self) -> BenchmarkSuiteConfig:
        """Enforce ISSUE-181 full-split, phase, dual-regime, diversity, and power rules."""
        # 1. Full-split discipline in publication mode
        if self.protocol_mode == "publication":
            if self.dataset.limit is not None:
                raise ValueError(
                    f"Publication benchmark {self.manifest.benchmark_id!r} forbids "
                    f"dataset.limit truncation (got limit={self.dataset.limit}). "
                    "Set limit: null for full-split execution."
                )
            if (
                self.dataset.splits is not None
                and self.dataset.splits.limit is not None
            ):
                raise ValueError(
                    f"Publication benchmark {self.manifest.benchmark_id!r} forbids "
                    f"dataset.splits.limit truncation (got limit={self.dataset.splits.limit})."
                )

        # 2. Phase <-> Pipeline factory consistency
        if (
            self.phase == "phase1_kg"
            and self.pipeline.factory_name != "build_kg_benchmark_pipeline"
        ):
            raise ValueError(
                f"phase1_kg benchmark {self.manifest.benchmark_id!r} must use "
                f"'build_kg_benchmark_pipeline', got {self.pipeline.factory_name!r}."
            )
        if self.phase == "phase2_argument_graph":
            allowed_p2 = {"build_argument_benchmark_pipeline"}
            if self.dataset.dataset_type == "scifact":
                allowed_p2.add("build_theorynet_benchmark_pipeline")
            if self.pipeline.factory_name not in allowed_p2:
                raise ValueError(
                    f"phase2_argument_graph benchmark {self.manifest.benchmark_id!r} must use "
                    f"one of {sorted(allowed_p2)}, got {self.pipeline.factory_name!r}."
                )
        if (
            self.phase == "phase3_theorynet"
            and self.pipeline.factory_name != "build_theorynet_benchmark_pipeline"
        ):
            raise ValueError(
                f"phase3_theorynet benchmark {self.manifest.benchmark_id!r} must use "
                f"'build_theorynet_benchmark_pipeline', got {self.pipeline.factory_name!r}."
            )

        # 3. Mandatory Phase-2 Argument Mining dual-regime configuration
        if (
            self.phase == "phase2_argument_graph"
            and self.dataset.dataset_type in _DUAL_REGIME_REQUIRED_DATASETS
        ):
            if self.dual_regime is None or not self.dual_regime.enabled:
                raise ValueError(
                    f"Phase-2 argument benchmark {self.manifest.benchmark_id!r} "
                    f"({self.dataset.dataset_type}) requires dual_regime.enabled=True "
                    "declaring both 'end_to_end' and 'oracle_adu'."
                )
            if not {"end_to_end", "oracle_adu"}.issubset(
                self.dual_regime.required_regimes
            ):
                raise ValueError(
                    f"Phase-2 argument benchmark {self.manifest.benchmark_id!r} "
                    "requires both 'end_to_end' and 'oracle_adu' in dual_regime.required_regimes."
                )

        # 4. SciERC granularity modes declaration
        if self.dataset.dataset_type == "scierc":
            if self.dataset.granularity not in ("entity", "mention"):
                raise ValueError(
                    f"SciERC benchmark {self.manifest.benchmark_id!r} must declare "
                    "dataset.granularity ('entity' or 'mention')."
                )
            if self.protocol_mode == "publication" and not {
                "entity",
                "mention",
            }.issubset(self.dataset.granularity_modes):
                raise ValueError(
                    f"SciERC publication benchmark {self.manifest.benchmark_id!r} must "
                    "declare both 'entity' and 'mention' in dataset.granularity_modes."
                )

        # 5. Comparator uniqueness & regime separation
        seen_ids: set[str] = set()
        for comp in self.comparators:
            if comp.system_id in seen_ids:
                raise ValueError(
                    f"Duplicate comparator system_id {comp.system_id!r} in "
                    f"benchmark {self.manifest.benchmark_id!r}."
                )
            seen_ids.add(comp.system_id)
            if (
                comp.regime == "supervised_upper_bound"
                and comp.include_in_statistical_winner_table
            ):
                raise ValueError(
                    f"Supervised upper-bound comparator {comp.system_id!r} cannot "
                    "be included in same-regime statistical winner tables."
                )

        # 6. Publication-mode backbone diversity (>= 2) and multi-seed stability (k >= 3)
        distinct_backbones = {b.backbone_id for b in self.execution.backbones}
        distinct_seeds = set(self.execution.seeds)
        if self.protocol_mode == "publication" and self.execution.strict_guardrails:
            if len(distinct_backbones) < 2:
                raise ValueError(
                    f"Publication benchmark {self.manifest.benchmark_id!r} requires "
                    f">= 2 distinct backbones in execution.backbones, got "
                    f"{len(distinct_backbones)}."
                )
            if len(distinct_seeds) < 3:
                raise ValueError(
                    f"Publication benchmark {self.manifest.benchmark_id!r} requires "
                    f">= 3 distinct seeds in execution.seeds, got {len(distinct_seeds)}."
                )

        # 7. Low-power (N < 20) Tier-3 STNB case-study framing guardrail
        is_low_power_suite = self.dataset.dataset_type == "stnb" or (
            self.dataset.expected_min_documents is not None
            and self.dataset.expected_min_documents
            < self.execution.low_power_cluster_threshold
        )
        if (
            self.protocol_mode == "publication"
            and is_low_power_suite
            and not self.case_study_low_power_framing
        ):
            raise ValueError(
                f"Low-power benchmark {self.manifest.benchmark_id!r} "
                f"(dataset_type={self.dataset.dataset_type!r}, "
                f"expected_min_documents={self.dataset.expected_min_documents}, "
                f"threshold={self.execution.low_power_cluster_threshold}) must set "
                "case_study_low_power_framing=True."
            )
        return self

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable protocol config fingerprint."""
        return {
            "class": type(self).__name__,
            "schema_version": self.schema_version,
            "benchmark_id": self.manifest.benchmark_id,
            "phase": self.phase,
            "protocol_mode": self.protocol_mode,
            "pipeline": self.pipeline.model_dump(mode="json"),
            "dataset": self.dataset.model_dump(mode="json"),
            "manifest": self.manifest.model_dump(mode="json"),
            "prompt_lock_path": self.prompt_lock_path,
            "dev_adapted_preset": (
                self.dev_adapted_preset.model_dump(mode="json")
                if self.dev_adapted_preset is not None
                else None
            ),
            "dual_regime": (
                self.dual_regime.model_dump(mode="json")
                if self.dual_regime is not None
                else None
            ),
            "comparators": [c.model_dump(mode="json") for c in self.comparators],
            "execution": self.execution.model_dump(mode="json"),
            "metrics": list(self.metrics),
            "primary_metric_name": self.primary_metric_name,
            "bootstrap_resamples": self.bootstrap_resamples,
            "seed": self.seed,
            "case_study_low_power_framing": self.case_study_low_power_framing,
        }


class ProtocolGuardrailIssue(BaseModel):
    """Non-fatal warning or informational guardrail note from validation."""

    model_config = ConfigDict(frozen=True)

    code: str
    severity: Literal["warning", "info"]
    message: str


class ProtocolValidationResult(BaseModel):
    """Structured output returned by :func:`validate_benchmark_suite_config`."""

    model_config = ConfigDict(frozen=True)

    benchmark_id: str
    phase: ExecutionPhase
    protocol_mode: ProtocolMode
    prompt_regime: PromptRegime
    episteme_prompt_fp: str | None = None
    baseline_prompt_fp: str | None = None
    prompt_lock_verified: bool = False
    few_shot_doc_ids: tuple[str, ...] = ()
    dataset_type: DatasetType
    manifest_dataset_key: str | None = None
    datasets_manifest_verified: bool = False
    dual_regime_enabled: bool = False
    same_regime_comparator_ids: tuple[str, ...] = ()
    supervised_reference_ids: tuple[str, ...] = ()
    backbone_count: int = 0
    seed_count: int = 0
    low_power_guardrail_active: bool = False
    config_fingerprint: str
    warnings: tuple[ProtocolGuardrailIssue, ...] = ()


def check_same_regime_winner_eligibility(
    comparators: Sequence[ComparatorSpec],
    system_id: str,
) -> bool:
    """Return ``True`` iff ``system_id`` is eligible for same-regime winner tables.

    Parameters
    ----------
    comparators : Sequence of ComparatorSpec
        Declared comparator matrix entries.
    system_id : str
        Target system identifier to check.

    Returns
    -------
    bool
        ``False`` if ``system_id`` is tagged ``supervised_upper_bound`` or
        explicitly excluded from statistical winner tables.
    """
    for comp in comparators:
        if comp.system_id == system_id:
            return (
                comp.regime != "supervised_upper_bound"
                and comp.include_in_statistical_winner_table
            )
    return True


def enforce_low_power_case_study_guardrail(
    document_count: int,
    *,
    threshold: int = 20,
) -> tuple[bool, str | None]:
    """Evaluate the ``N < 20`` low-power guardrail for cluster-level inference.

    Parameters
    ----------
    document_count : int
        Number of independent document clusters :math:`N`.
    threshold : int, default 20
        Minimum cluster count required for asymptotic/BCa significance claims.

    Returns
    -------
    tuple of (bool, str or None)
        ``(is_low_power, advisory_note)``.
    """
    if document_count < threshold:
        min_p = 2.0 ** (1 - max(1, document_count))
        return (
            True,
            (
                f"Low-power cluster sample (N={document_count} < {threshold}): "
                "suppress asymptotic winner claims and BCa intervals; frame as a "
                f"qualitative/error-analysis case study (exact sign-flip floor p_min={min_p:.4g})."
            ),
        )
    return False, None


def load_benchmark_suite_config(path: str | Path) -> BenchmarkSuiteConfig:
    """Load and validate a declarative ``benchmark.yaml`` file.

    Parameters
    ----------
    path : str or Path
        Filesystem path to ``benchmark.yaml``.

    Returns
    -------
    BenchmarkSuiteConfig
        Validated suite protocol specification.
    """
    cfg_path = Path(path)
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Benchmark suite config not found: {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise TypeError(
            f"Expected YAML mapping in {cfg_path}, got {type(raw).__name__}."
        )
    return BenchmarkSuiteConfig.model_validate(raw)


def _verify_datasets_manifest_key(
    dataset_key: str,
    datasets_manifest_path: Path,
) -> None:
    """Verify ``dataset_key`` is registered in ``benchmarks/shared/datasets.yaml``."""
    if not datasets_manifest_path.is_file():
        raise FileNotFoundError(
            f"Shared datasets manifest not found: {datasets_manifest_path}"
        )
    raw = yaml.safe_load(datasets_manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping) or not isinstance(raw.get("datasets"), Mapping):
        raise TypeError(
            f"Invalid datasets manifest structure in {datasets_manifest_path}."
        )
    datasets = raw["datasets"]
    if dataset_key not in datasets:
        raise ValueError(
            f"Dataset key {dataset_key!r} is not registered in "
            f"{datasets_manifest_path} (available: {sorted(datasets)})."
        )


def validate_benchmark_suite_config(
    config_or_path: BenchmarkSuiteConfig | str | Path,
    *,
    base_dir: Path | None = None,
    verify_prompt_governance: bool = True,
    test_doc_ids: Collection[str] | None = None,
    datasets_manifest_path: Path | None = None,
) -> ProtocolValidationResult:
    """Validate a ``benchmark.yaml`` protocol config, prompt lock, and guardrails.

    Parameters
    ----------
    config_or_path : BenchmarkSuiteConfig or str or Path
        Pre-parsed config instance or filesystem path to ``benchmark.yaml``.
    base_dir : Path or None, optional
        Base directory for resolving relative ``prompt_lock_path`` and bundle
        paths. Defaults to the parent directory of ``config_or_path`` when a
        path is supplied.
    verify_prompt_governance : bool, default True
        When ``True``, loads any declared ``prompt_lock_path`` and invokes
        :func:`resolve_prompt_governance` to verify canonical digests, Tier-1
        parity, and test-split disjointness.
    test_doc_ids : Collection of str or None, optional
        Optional target test-split document IDs checked for few-shot leakage.
    datasets_manifest_path : Path or None, optional
        Optional path to ``benchmarks/shared/datasets.yaml`` to cross-check
        ``dataset.manifest_dataset_key``.

    Returns
    -------
    ProtocolValidationResult
        Structured validation summary including fingerprints, comparator regime
        partitions, and non-fatal guardrail warnings.
    """
    resolved_base_dir = base_dir
    if isinstance(config_or_path, BenchmarkSuiteConfig):
        cfg = config_or_path
    else:
        cfg_path = Path(config_or_path)
        cfg = load_benchmark_suite_config(cfg_path)
        if resolved_base_dir is None:
            resolved_base_dir = cfg_path.resolve().parent

    warnings: list[ProtocolGuardrailIssue] = []

    distinct_backbones = {b.backbone_id for b in cfg.execution.backbones}
    distinct_seeds = set(cfg.execution.seeds)
    if len(distinct_backbones) < 2:
        warnings.append(
            ProtocolGuardrailIssue(
                code="backbone_diversity",
                severity="warning",
                message=(
                    f"Only {len(distinct_backbones)} distinct backbone(s) configured; "
                    "publication protocol recommends >= 2 (e.g., 1 frontier API + 1 open-weights)."
                ),
            )
        )
    if len(distinct_seeds) < 3:
        warnings.append(
            ProtocolGuardrailIssue(
                code="multi_seed_stability",
                severity="warning",
                message=(
                    f"Only {len(distinct_seeds)} distinct seed(s) configured; "
                    "publication protocol recommends k >= 3."
                ),
            )
        )

    low_power_active = False
    if cfg.dataset.dataset_type == "stnb":
        low_power_active, note = enforce_low_power_case_study_guardrail(
            cfg.dataset.expected_min_documents or 4,
            threshold=cfg.execution.low_power_cluster_threshold,
        )
        if note:
            warnings.append(
                ProtocolGuardrailIssue(
                    code="low_power_case_study",
                    severity="info",
                    message=note,
                )
            )
    elif cfg.dataset.expected_min_documents is not None:
        low_power_active, note = enforce_low_power_case_study_guardrail(
            cfg.dataset.expected_min_documents,
            threshold=cfg.execution.low_power_cluster_threshold,
        )
        if note:
            warnings.append(
                ProtocolGuardrailIssue(
                    code="low_power_case_study",
                    severity="info",
                    message=note,
                )
            )

    if cfg.manifest.prompt_regime == "zero_tuning_schema_only" and (
        cfg.dev_adapted_preset is not None
    ):
        warnings.append(
            ProtocolGuardrailIssue(
                code="paired_dev_adapted_preset",
                severity="info",
                message=(
                    "Paired dev_adapted_prompt preset declared alongside "
                    "zero_tuning_schema_only; keep both regimes strictly separated "
                    "in aggregated tables and run 2x2 ablation when comparing."
                ),
            )
        )

    prompt_lock: PromptLockManifest | None = None
    prompt_lock_verified = False
    ep_fp = cfg.manifest.episteme_prompt_fp
    bl_fp = cfg.manifest.baseline_prompt_fp
    few_shot_ids: tuple[str, ...] = ()

    if verify_prompt_governance:
        if cfg.prompt_lock_path:
            lock_path = Path(cfg.prompt_lock_path)
            if not lock_path.is_absolute() and resolved_base_dir is not None:
                lock_path = resolved_base_dir / lock_path
            prompt_lock = load_prompt_lock(lock_path)
            prompt_lock_verified = True
        gov = resolve_prompt_governance(
            cfg.manifest,
            base_dir=resolved_base_dir,
            prompt_lock=prompt_lock,
            test_doc_ids=test_doc_ids,
        )
        ep_fp = gov.episteme_prompt_fp
        bl_fp = gov.baseline_prompt_fp
        few_shot_ids = gov.prompt_lock.few_shot_doc_ids

    datasets_manifest_verified = False
    if datasets_manifest_path is not None and cfg.dataset.manifest_dataset_key:
        _verify_datasets_manifest_key(
            cfg.dataset.manifest_dataset_key,
            datasets_manifest_path,
        )
        datasets_manifest_verified = True

    same_regime_ids = tuple(
        c.system_id
        for c in cfg.comparators
        if c.regime != "supervised_upper_bound"
        and c.include_in_statistical_winner_table
    )
    supervised_ids = tuple(
        c.system_id for c in cfg.comparators if c.regime == "supervised_upper_bound"
    )

    return ProtocolValidationResult(
        benchmark_id=cfg.manifest.benchmark_id,
        phase=cfg.phase,
        protocol_mode=cfg.protocol_mode,
        prompt_regime=cfg.manifest.prompt_regime,
        episteme_prompt_fp=ep_fp,
        baseline_prompt_fp=bl_fp,
        prompt_lock_verified=prompt_lock_verified,
        few_shot_doc_ids=few_shot_ids,
        dataset_type=cfg.dataset.dataset_type,
        manifest_dataset_key=cfg.dataset.manifest_dataset_key,
        datasets_manifest_verified=datasets_manifest_verified,
        dual_regime_enabled=bool(
            cfg.dual_regime is not None and cfg.dual_regime.enabled
        ),
        same_regime_comparator_ids=same_regime_ids,
        supervised_reference_ids=supervised_ids,
        backbone_count=len(distinct_backbones),
        seed_count=len(distinct_seeds),
        low_power_guardrail_active=low_power_active,
        config_fingerprint=stable_fingerprint(cfg.fingerprint()),
        warnings=tuple(warnings),
    )


__all__ = [
    "ArgumentMiningDualRegimeSpec",
    "ArgumentMiningRegime",
    "BackboneSpec",
    "BenchmarkSuiteConfig",
    "ComparatorKind",
    "ComparatorRegime",
    "ComparatorSpec",
    "DatasetConfigSpec",
    "DatasetSplitSpec",
    "DatasetType",
    "DevAdaptedPromptPresetSpec",
    "ExecutionGridSpec",
    "ExecutionPhase",
    "PipelineFactoryName",
    "PipelineFactorySpec",
    "ProtocolGuardrailIssue",
    "ProtocolMode",
    "ProtocolValidationResult",
    "check_same_regime_winner_eligibility",
    "enforce_low_power_case_study_guardrail",
    "load_benchmark_suite_config",
    "validate_benchmark_suite_config",
]
