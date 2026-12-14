"""Command-line entrypoint for the standalone ``episteme-eval`` engine."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from episteme_eval import __version__
from episteme_eval.benchmarks.structuralist import load_structuralist_benchmark


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser for ``episteme-eval``.

    Returns
    -------
    argparse.ArgumentParser
        Configured CLI parser.
    """
    parser = argparse.ArgumentParser(
        prog="episteme-eval",
        description="Contract-driven scientific evaluation and benchmarking engine for Episteme.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    stnb_parser = subparsers.add_parser(
        "verify-stnb",
        help="Load and verify an STNB JSON-LD benchmark and its primary text anchors.",
    )
    stnb_parser.add_argument(
        "benchmark_path",
        type=Path,
        help="Path to the STNB JSON-LD file.",
    )
    stnb_parser.add_argument(
        "--regime",
        choices=("full_document_haystack", "oracle_span"),
        default="full_document_haystack",
        help="Evaluation input regime (default: full_document_haystack).",
    )
    stnb_parser.add_argument(
        "--source-text",
        type=Path,
        default=None,
        help="Optional explicit primary source text path.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``episteme-eval`` CLI entrypoint.

    Parameters
    ----------
    argv : Sequence of str or None, optional
        Optional argument list; defaults to ``sys.argv[1:]``.

    Returns
    -------
    int
        Process exit status code (``0`` on success).
    """
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "verify-stnb":
        regime: Literal["full_document_haystack", "oracle_span"] = args.regime
        bundle = load_structuralist_benchmark(
            args.benchmark_path,
            regime=regime,
            source_text_path=args.source_text,
        )
        summary = {
            "dataset_id": bundle.dataset_id,
            "language": bundle.language,
            "evaluation_regime": bundle.evaluation_regime,
            "schema_version": bundle.schema_config.version,
            "documents": len(bundle.documents),
            "chunks": len(bundle.chunks),
            "atoms": len(bundle.atoms),
            "relations": len(bundle.relations),
            "dataset_fingerprint": bundle.dataset_fingerprint,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
