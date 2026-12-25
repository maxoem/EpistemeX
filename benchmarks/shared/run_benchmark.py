#!/usr/bin/env python3
"""Reproducible CLI runner executing a ``benchmark.yaml`` via ``PerDocumentBenchmarkRunner``.

Loads a validated :class:`BenchmarkRunManifestConfig` and optional
``prompt_lock.json``, dispatches the requested Tier-1 dataset adapter, resolves
Episteme prompt regimes via :func:`prompts_domain_neutral` (for
``zero_tuning_schema_only``) or :class:`YamlBundlePromptProvider` (when
``prompt_bundle_path`` is supplied), and writes the resulting
:class:`PerDocumentBenchmarkReport` JSON artifact.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    EvaluationDomain,
    FewShotExemplar,
    PromptLockManifest,
)
from episteme_eval.alignment.triple_aligner import OptimalBipartiteTripleAligner
from episteme_eval.baselines.tier0_floors import HeuristicClauseTripleFloor
from episteme_eval.benchmarks import (
    BenchmarkBundle,
    load_abstrct,
    load_arg_microtexts,
    load_redocred,
    load_scierc,
    load_scifact,
    load_text2kgbench,
)
from episteme_eval.evaluators import (
    ArgumentHypergraphEvaluator,
    MultiModalGroundingEvaluator,
    SemanticTripleAlignScorer,
    StrictExactTripleEvaluator,
)
from episteme_eval.orchestration import (
    CANONICAL_DOMAIN_NEUTRAL_PROFILE,
    BenchmarkSuiteConfig,
    BenchmarkSystemSpec,
    EvaluationSuiteBuilder,
    PerDocumentBenchmarkReport,
    PerDocumentBenchmarkRunner,
    load_prompt_lock,
    resolve_prompt_governance,
    validate_benchmark_suite_config,
)
from episteme_eval.statistics import (
    ParetoEfficiencyEvaluator,
    StatisticalComparisonEngine,
)


def _load_bundle_from_config(cfg: dict[str, Any], base_dir: Path) -> BenchmarkBundle:
    """Instantiate the configured Tier-1 dataset adapter."""
    dataset_type = str(cfg["dataset_type"]).strip().lower()
    raw_path = Path(str(cfg["path"]))
    dataset_path = raw_path if raw_path.is_absolute() else base_dir / raw_path
    limit = int(cfg["limit"]) if cfg.get("limit") is not None else None

    if dataset_type == "scierc":
        granularity: Literal["entity", "mention"] = cfg.get("granularity", "entity")
        return load_scierc(dataset_path, limit=limit, granularity=granularity)
    if dataset_type == "redocred":
        rel_info = cfg.get("rel_info_path")
        rel_path = (
            (Path(rel_info) if Path(rel_info).is_absolute() else base_dir / rel_info)
            if rel_info
            else None
        )
        return load_redocred(dataset_path, rel_info_path=rel_path, limit=limit)
    if dataset_type in {"text2kgbench", "kelm_sub"}:
        ont = cfg.get("ontology_path")
        ont_path = (
            (Path(ont) if Path(ont).is_absolute() else base_dir / ont) if ont else None
        )
        return load_text2kgbench(
            dataset_path,
            ontology_path=ont_path,
            dataset_id=dataset_type,
            limit=limit,
        )
    if dataset_type == "arg_microtexts":
        lang: Literal["de", "en", "both"] = cfg.get("language", "both")
        return load_arg_microtexts(dataset_path, language=lang, limit=limit)
    if dataset_type == "abstrct":
        return load_abstrct(dataset_path, limit=limit)
    if dataset_type == "scifact":
        corpus = cfg.get("corpus_path")
        corpus_path = (
            (Path(corpus) if Path(corpus).is_absolute() else base_dir / corpus)
            if corpus
            else None
        )
        return load_scifact(dataset_path, corpus_path=corpus_path, limit=limit)
    raise ValueError(f"Unsupported dataset_type: {dataset_type!r}")


def resolve_prompt_provider(
    manifest_cfg: BenchmarkRunManifestConfig,
    base_dir: Path,
    *,
    few_shot_exemplars: Sequence[FewShotExemplar] | None = None,
) -> Any:
    """Resolve the active Episteme ``PromptProvider`` for ``manifest_cfg``.

    In ``zero_tuning_schema_only``, returns :func:`prompts_domain_neutral` and
    verifies that any explicit YAML ``prompt_bundle_path`` matches the canonical
    frozen domain-neutral profile, digest, and zero adaptation overrides. In
    ``dev_adapted_prompt``, loads :class:`YamlBundlePromptProvider` when
    ``prompt_bundle_path`` is supplied, forwards ``episteme_task_framing`` and
    ``few_shot_exemplars``, and rejects bundles declaring
    ``zero_tuning_schema_only``.
    """
    from episteme_pipeline.prompts.providers import (
        YamlBundlePromptProvider,
        prompts_domain_neutral,
    )

    canonical = prompts_domain_neutral()
    if manifest_cfg.prompt_regime == "zero_tuning_schema_only":
        if manifest_cfg.prompt_bundle_path:
            bundle_path = Path(manifest_cfg.prompt_bundle_path)
            if not bundle_path.is_absolute():
                bundle_path = base_dir / bundle_path
            provider = YamlBundlePromptProvider(bundle_path)
            if provider.profile_name != CANONICAL_DOMAIN_NEUTRAL_PROFILE:
                raise ValueError(
                    f"zero_tuning_schema_only requires "
                    f"profile_name={CANONICAL_DOMAIN_NEUTRAL_PROFILE!r}, got "
                    f"{provider.profile_name!r} in {bundle_path}."
                )
            if provider.prompt_regime not in (None, "zero_tuning_schema_only"):
                raise ValueError(
                    f"zero_tuning_schema_only rejects bundle {bundle_path} "
                    f"declaring prompt_regime={provider.prompt_regime!r}."
                )
            if provider.has_adaptation_overrides():
                raise ValueError(
                    f"zero_tuning_schema_only rejects bundle {bundle_path} "
                    "containing top-level framing or baseline overrides."
                )
            if provider.bundle_fingerprint() != canonical.bundle_fingerprint():
                raise ValueError(
                    f"zero_tuning_schema_only frozen-prompt violation: {bundle_path} "
                    f"fingerprint {provider.bundle_fingerprint()!r} does not match "
                    f"canonical {canonical.bundle_fingerprint()!r}."
                )
            return provider
        return canonical

    if manifest_cfg.prompt_bundle_path:
        bundle_path = Path(manifest_cfg.prompt_bundle_path)
        if not bundle_path.is_absolute():
            bundle_path = base_dir / bundle_path
        if bundle_path.suffix.lower() in {".yaml", ".yml"}:
            provider = YamlBundlePromptProvider(
                bundle_path,
                episteme_task_framing=manifest_cfg.episteme_task_framing,
                few_shot_exemplars=(
                    few_shot_exemplars
                    if few_shot_exemplars is not None
                    else manifest_cfg.few_shot_exemplars
                ),
            )
            if provider.prompt_regime == "zero_tuning_schema_only":
                raise ValueError(
                    f"dev_adapted_prompt rejects frozen bundle {bundle_path} "
                    "declaring prompt_regime='zero_tuning_schema_only'."
                )
            return provider
    return canonical


def _load_prompt_lock_if_configured(
    raw: dict[str, Any], base_dir: Path
) -> PromptLockManifest | None:
    """Load optional ``prompt_lock_path`` declared in a benchmark YAML config."""
    lock_path_raw = raw.get("prompt_lock_path")
    if not lock_path_raw:
        return None
    lock_path = Path(str(lock_path_raw))
    if not lock_path.is_absolute():
        lock_path = base_dir / lock_path
    return load_prompt_lock(lock_path)


def _build_default_suite(bundle: BenchmarkBundle) -> Any:
    """Construct a default zero-embedding evaluation suite matching ``bundle`` domain."""
    if bundle.entities or bundle.triples:
        ignore_types = bool(bundle.metadata.get("untyped_gold_entities", False))
        aligner = OptimalBipartiteTripleAligner(
            domain=EvaluationDomain.KNOWLEDGE_GRAPH,
            schema=bundle.schema_config,
            ignore_node_types=ignore_types,
        )
        return (
            EvaluationSuiteBuilder()
            .with_aligner(aligner)
            .with_evaluator(StrictExactTripleEvaluator(schema=bundle.schema_config))
            .with_evaluator(SemanticTripleAlignScorer())
            .build()
        )
    if bundle.atoms or bundle.relations:
        aligner = OptimalBipartiteTripleAligner(
            domain=EvaluationDomain.ARGUMENT_HYPERGRAPH,
            schema=bundle.schema_config,
        )
        return (
            EvaluationSuiteBuilder()
            .with_aligner(aligner)
            .with_evaluator(ArgumentHypergraphEvaluator(schema=bundle.schema_config))
            .build()
        )
    return (
        EvaluationSuiteBuilder().with_evaluator(MultiModalGroundingEvaluator()).build()
    )


async def run_benchmark_from_yaml(
    config_path: Path,
    *,
    output_path: Path | None = None,
    checkpoint_dir: Path | None = None,
    systems: Sequence[BenchmarkSystemSpec] = (),
) -> PerDocumentBenchmarkReport:
    """Execute a benchmark suite defined in ``config_path``."""
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"Expected YAML mapping in {config_path}.")

    base_dir = config_path.resolve().parent
    protocol_cfg = (
        BenchmarkSuiteConfig.model_validate(raw)
        if ("phase" in raw or "protocol_mode" in raw)
        else None
    )
    manifest_cfg = (
        protocol_cfg.manifest
        if protocol_cfg is not None
        else BenchmarkRunManifestConfig.model_validate(raw["manifest"])
    )
    prompt_lock = _load_prompt_lock_if_configured(raw, base_dir)

    bundle = _load_bundle_from_config(raw["dataset"], base_dir)
    if protocol_cfg is not None:
        validate_benchmark_suite_config(
            protocol_cfg,
            base_dir=base_dir,
            verify_prompt_governance=True,
            test_doc_ids=bundle.document_ids,
            datasets_manifest_path=(Path(__file__).resolve().parent / "datasets.yaml"),
        )
    suite = _build_default_suite(bundle)
    resolved_ckpt = checkpoint_dir or (
        Path(str(raw["checkpoint_dir"])) if raw.get("checkpoint_dir") else None
    )
    if resolved_ckpt is not None and not resolved_ckpt.is_absolute():
        resolved_ckpt = base_dir / resolved_ckpt

    runner = PerDocumentBenchmarkRunner(
        manifest_config=manifest_cfg,
        suite=suite,
        prompt_lock=prompt_lock,
        stats_engine=StatisticalComparisonEngine(
            resamples=int(raw.get("bootstrap_resamples", 2000)),
            seed=int(raw.get("seed", 42)),
        ),
        pareto_evaluator=ParetoEfficiencyEvaluator(),
        checkpoint_dir=resolved_ckpt,
        primary_metric_name=raw.get("primary_metric_name"),
        base_dir=base_dir,
    )
    report = await runner.run(bundle, systems)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``run_benchmark.py``."""
    parser = argparse.ArgumentParser(
        description="Run a reproducible per-document Episteme benchmark config."
    )
    parser.add_argument("config", type=Path, help="Path to benchmark.yaml config.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output path for JSON PerDocumentBenchmarkReport.",
    )
    parser.add_argument(
        "--checkpoint-dir",
        type=Path,
        default=None,
        help="Optional override directory for per-document checkpoints.",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate manifest, prompt lock, leakage, and dataset loading without running systems.",
    )
    parser.add_argument(
        "--allow-missing-dataset",
        action="store_true",
        help="With --validate-only, validate protocol config and prompt lock even if local corpus files are absent.",
    )
    parser.add_argument(
        "--tier0-floor",
        action="store_true",
        help="Run the deterministic zero-API HeuristicClauseTripleFloor baseline.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run ``run_benchmark.py`` CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        raw = yaml.safe_load(args.config.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise TypeError(f"Expected YAML mapping in {args.config}.")
        base_dir = args.config.resolve().parent
        protocol_cfg = (
            BenchmarkSuiteConfig.model_validate(raw)
            if ("phase" in raw or "protocol_mode" in raw)
            else None
        )
        manifest_cfg = (
            protocol_cfg.manifest
            if protocol_cfg is not None
            else BenchmarkRunManifestConfig.model_validate(raw["manifest"])
        )
        prompt_lock = _load_prompt_lock_if_configured(raw, base_dir)
        bundle: BenchmarkBundle | None
        try:
            bundle = _load_bundle_from_config(raw["dataset"], base_dir)
        except FileNotFoundError:
            if args.validate_only and args.allow_missing_dataset:
                bundle = None
            else:
                raise
        test_doc_ids = bundle.document_ids if bundle is not None else ()
        protocol_result = None
        if protocol_cfg is not None:
            protocol_result = validate_benchmark_suite_config(
                protocol_cfg,
                base_dir=base_dir,
                verify_prompt_governance=True,
                test_doc_ids=test_doc_ids,
                datasets_manifest_path=(
                    Path(__file__).resolve().parent / "datasets.yaml"
                ),
            )
        gov = resolve_prompt_governance(
            manifest_cfg,
            base_dir=base_dir,
            prompt_lock=prompt_lock,
            test_doc_ids=test_doc_ids,
        )
        provider = resolve_prompt_provider(
            gov.manifest_config,
            base_dir,
            few_shot_exemplars=gov.few_shot_exemplars,
        )
        if args.validate_only:
            summary: dict[str, Any] = {
                "benchmark_id": gov.manifest_config.benchmark_id,
                "prompt_regime": gov.manifest_config.prompt_regime,
                "prompt_provider": type(provider).__name__,
                "episteme_prompt_fp": gov.episteme_prompt_fp,
                "baseline_prompt_fp": gov.baseline_prompt_fp,
                "prompt_lock_verified": prompt_lock is not None,
                "few_shot_doc_ids": list(gov.prompt_lock.few_shot_doc_ids),
                "dataset_id": bundle.dataset_id if bundle is not None else None,
                "document_count": len(bundle.documents) if bundle is not None else 0,
                "dataset_fingerprint": (
                    bundle.dataset_fingerprint if bundle is not None else None
                ),
            }
            if protocol_result is not None:
                summary["protocol"] = protocol_result.model_dump(mode="json")
            print(json.dumps(summary, indent=2))
            return 0
        if args.tier0_floor:
            floor = HeuristicClauseTripleFloor(schema=bundle.schema_config)
            spec = BenchmarkSystemSpec.from_baseline(
                floor.name,
                floor,
                label="Heuristic Clause Floor (Tier 0)",
                kind="tier0_floor",
                is_baseline=True,
            )
            report = asyncio.run(
                run_benchmark_from_yaml(
                    args.config,
                    output_path=args.output,
                    checkpoint_dir=args.checkpoint_dir,
                    systems=[spec],
                )
            )
            if args.output is None:
                print(report.model_dump_json(indent=2))
            return 0
        print(
            "ERROR: Pass --tier0-floor, use --validate-only, or pass explicit "
            "BenchmarkSystemSpec instances programmatically via run_benchmark_from_yaml(..., systems=...).",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
