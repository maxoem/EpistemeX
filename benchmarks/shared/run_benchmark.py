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
    BenchmarkSystemSpec,
    EvaluationSuiteBuilder,
    PerDocumentBenchmarkReport,
    PerDocumentBenchmarkRunner,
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
        return load_arg_microtexts(dataset_path, limit=limit)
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
    manifest_cfg: BenchmarkRunManifestConfig, base_dir: Path
) -> Any:
    """Resolve the active Episteme ``PromptProvider`` for ``manifest_cfg``.

    Calls :func:`prompts_domain_neutral` explicitly for
    ``zero_tuning_schema_only`` unless an explicit YAML ``prompt_bundle_path``
    is configured, in which case :class:`YamlBundlePromptProvider` is used.
    """
    from episteme_pipeline.prompts.providers import (
        YamlBundlePromptProvider,
        prompts_domain_neutral,
    )

    if manifest_cfg.prompt_bundle_path:
        bundle_path = Path(manifest_cfg.prompt_bundle_path)
        if not bundle_path.is_absolute():
            bundle_path = base_dir / bundle_path
        if bundle_path.suffix.lower() in {".yaml", ".yml"}:
            return YamlBundlePromptProvider(bundle_path)
    return prompts_domain_neutral()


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
    return PromptLockManifest.model_validate_json(lock_path.read_text(encoding="utf-8"))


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
    manifest_cfg = BenchmarkRunManifestConfig.model_validate(raw["manifest"])
    prompt_lock = _load_prompt_lock_if_configured(raw, base_dir)

    bundle = _load_bundle_from_config(raw["dataset"], base_dir)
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
        manifest_cfg = BenchmarkRunManifestConfig.model_validate(raw["manifest"])
        prompt_lock = _load_prompt_lock_if_configured(raw, base_dir)
        bundle = _load_bundle_from_config(raw["dataset"], base_dir)
        manifest_cfg.validate_no_test_leakage(bundle.document_ids)
        if prompt_lock is not None:
            if prompt_lock.prompt_regime != manifest_cfg.prompt_regime:
                raise ValueError(
                    f"PromptLockManifest regime {prompt_lock.prompt_regime!r} does not "
                    f"match manifest regime {manifest_cfg.prompt_regime!r}."
                )
            prompt_lock.validate_against_test_split(bundle.document_ids)
        provider = resolve_prompt_provider(manifest_cfg, base_dir)
        if args.validate_only:
            summary = {
                "benchmark_id": manifest_cfg.benchmark_id,
                "prompt_regime": manifest_cfg.prompt_regime,
                "prompt_provider": type(provider).__name__,
                "prompt_lock_verified": prompt_lock is not None,
                "dataset_id": bundle.dataset_id,
                "document_count": len(bundle.documents),
                "dataset_fingerprint": bundle.dataset_fingerprint,
            }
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
