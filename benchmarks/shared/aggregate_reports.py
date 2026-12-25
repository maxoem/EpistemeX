#!/usr/bin/env python3
"""CLI validator and multi-benchmark report aggregator (ISSUE-181).

Supports two offline, zero-``episteme_pipeline`` workflows:
1. ``--validate-configs <benchmark.yaml ...>``: validates declarative suite
   configs, full-split discipline, dual-regime Argument Mining rules,
   supervised upper-bound separation, ``prompt_lock.json`` digests, and
   ``benchmarks/shared/datasets.yaml`` registrations.
2. ``--input <report.json|dir ...>``: aggregates persisted
   ``PerDocumentBenchmarkReport``, ``OracleVsCompoundedResult``,
   ``CrossSchemaTransferReport``, and ``PromptArchitectureAblationReport`` JSON
   artifacts (plus optional ``--supervised-references``) into publication-ready
   JSON and Markdown summaries.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from episteme_contracts.ablation import OracleVsCompoundedResult
from episteme_eval.orchestration import (
    AggregatedBenchmarkReport,
    BenchmarkReportAggregator,
    CrossSchemaTransferReport,
    PerDocumentBenchmarkReport,
    PromptArchitectureAblationReport,
    SupervisedReferenceRow,
    load_report_artifact,
    validate_benchmark_suite_config,
)

DEFAULT_DATASETS_MANIFEST = Path(__file__).resolve().parent / "datasets.yaml"


def _expand_input_paths(raw_paths: Sequence[Path]) -> list[Path]:
    """Expand files and directories (non-recursive ``*.json``) deterministically."""
    resolved: list[Path] = []
    for raw in raw_paths:
        if raw.is_dir():
            resolved.extend(sorted(raw.glob("*.json")))
        elif raw.is_file():
            resolved.append(raw)
        else:
            raise FileNotFoundError(f"Report input path not found: {raw}")
    return resolved


def _load_supervised_references(path: Path) -> list[SupervisedReferenceRow]:
    """Load an array of :class:`SupervisedReferenceRow` objects from JSON."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise TypeError(f"Expected JSON list in supervised references file {path}.")
    return [SupervisedReferenceRow.model_validate(item) for item in payload]


def aggregate_report_paths(
    input_paths: Sequence[Path],
    *,
    supervised_references_path: Path | None = None,
    low_power_threshold: int = 20,
) -> AggregatedBenchmarkReport:
    """Load and aggregate persisted benchmark JSON report artifacts."""
    per_doc: list[PerDocumentBenchmarkReport] = []
    oracle_vs_comp: list[OracleVsCompoundedResult] = []
    transfers: list[CrossSchemaTransferReport] = []
    ablations: list[PromptArchitectureAblationReport] = []

    for json_path in _expand_input_paths(input_paths):
        artifact = load_report_artifact(json_path)
        if isinstance(artifact, PerDocumentBenchmarkReport):
            per_doc.append(artifact)
        elif isinstance(artifact, OracleVsCompoundedResult):
            oracle_vs_comp.append(artifact)
        elif isinstance(artifact, CrossSchemaTransferReport):
            transfers.append(artifact)
        elif isinstance(artifact, PromptArchitectureAblationReport):
            ablations.append(artifact)

    sup_refs = (
        _load_supervised_references(supervised_references_path)
        if supervised_references_path is not None
        else []
    )
    aggregator = BenchmarkReportAggregator(low_power_threshold=low_power_threshold)
    return aggregator.aggregate(
        per_document_reports=per_doc,
        oracle_vs_compounded_results=oracle_vs_comp,
        transfer_reports=transfers,
        prompt_ablation_reports=ablations,
        supervised_references=sup_refs,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``aggregate_reports.py``."""
    parser = argparse.ArgumentParser(
        description="Validate ISSUE-181 benchmark.yaml configs or aggregate JSON reports."
    )
    parser.add_argument(
        "--validate-configs",
        nargs="+",
        type=Path,
        default=None,
        help="Validate one or more declarative benchmark.yaml suite configs.",
    )
    parser.add_argument(
        "--datasets-manifest",
        type=Path,
        default=DEFAULT_DATASETS_MANIFEST,
        help="Path to shared datasets.yaml manifest for key verification.",
    )
    parser.add_argument(
        "--input",
        nargs="+",
        type=Path,
        default=None,
        help="Input benchmark report JSON files or directories containing *.json.",
    )
    parser.add_argument(
        "--supervised-references",
        type=Path,
        default=None,
        help="Optional JSON list of isolated SupervisedReferenceRow entries.",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=None,
        help="Optional output path for AggregatedBenchmarkReport JSON.",
    )
    parser.add_argument(
        "--output-markdown",
        type=Path,
        default=None,
        help="Optional output path for publication-ready Markdown summary.",
    )
    parser.add_argument(
        "--fingerprint-width",
        type=int,
        default=12,
        help="Prefix width for SHA-256 prompt fingerprints (0 prints full digest).",
    )
    parser.add_argument(
        "--low-power-threshold",
        type=int,
        default=20,
        help="Minimum cluster count before flagging low_power=True (default: 20).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run ``aggregate_reports.py`` CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.validate_configs:
            manifest_path = (
                args.datasets_manifest
                if args.datasets_manifest and args.datasets_manifest.is_file()
                else None
            )
            results = [
                validate_benchmark_suite_config(
                    cfg_path,
                    verify_prompt_governance=True,
                    datasets_manifest_path=manifest_path,
                ).model_dump(mode="json")
                for cfg_path in args.validate_configs
            ]
            print(
                json.dumps(
                    {"validated_count": len(results), "suites": results}, indent=2
                )
            )
            if not args.input:
                return 0

        if not args.input:
            print(
                "ERROR: Specify --validate-configs and/or --input report JSON paths.",
                file=sys.stderr,
            )
            return 2

        report = aggregate_report_paths(
            args.input,
            supervised_references_path=args.supervised_references,
            low_power_threshold=args.low_power_threshold,
        )
        fp_width = args.fingerprint_width if args.fingerprint_width > 0 else None
        markdown = report.to_markdown(fingerprint_width=fp_width)

        if args.output_json is not None:
            args.output_json.parent.mkdir(parents=True, exist_ok=True)
            args.output_json.write_text(
                report.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
        if args.output_markdown is not None:
            args.output_markdown.parent.mkdir(parents=True, exist_ok=True)
            args.output_markdown.write_text(markdown, encoding="utf-8")
        if args.output_json is None and args.output_markdown is None:
            print(markdown)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
