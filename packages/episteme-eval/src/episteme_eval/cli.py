"""Command-line entrypoint for the standalone ``episteme-eval`` engine."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from episteme_eval import __version__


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
    parser.parse_args(list(argv) if argv is not None else None)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
