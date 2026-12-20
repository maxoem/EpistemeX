#!/usr/bin/env python3
"""Reproducible dataset acquisition and SHA-256 integrity verifier (ISSUE-178).

Keeps third-party benchmark corpora outside Git while pinning URLs and SHA-256
checksums in ``benchmarks/shared/datasets.yaml``. Verification fails fast with
:class:`DatasetVerificationError` (and non-zero CLI exit status) on missing
files, unpinned checksums, or corrupted/mismatched SHA-256 digests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parent / "datasets.yaml"
DEFAULT_BASE_DIR = Path(__file__).resolve().parents[2]


class DatasetVerificationError(RuntimeError):
    """Raised when a dataset file is missing, unpinned, or fails SHA-256 checks."""


def compute_sha256(file_path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 digest of ``file_path``.

    Parameters
    ----------
    file_path : Path
        Target file path.

    Returns
    -------
    str
        Lowercase hexadecimal SHA-256 digest.
    """
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def load_dataset_manifest(manifest_path: Path) -> dict[str, Any]:
    """Load and validate a YAML dataset manifest.

    Parameters
    ----------
    manifest_path : Path
        Path to ``datasets.yaml``.

    Returns
    -------
    dict of str to Any
        Parsed manifest mapping containing a ``datasets`` section.

    Raises
    ------
    FileNotFoundError
        If ``manifest_path`` does not exist.
    TypeError
        If the YAML structure is invalid.
    """
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Dataset manifest not found: {manifest_path}")
    payload = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("datasets"), dict):
        raise TypeError(
            f"Dataset manifest {manifest_path} must be a mapping with a 'datasets' mapping."
        )
    return payload


def _select_datasets(
    manifest: dict[str, Any],
    datasets: Sequence[str] | None,
) -> dict[str, dict[str, Any]]:
    """Return subset of manifest datasets requested by name."""
    all_datasets: dict[str, dict[str, Any]] = manifest["datasets"]
    if not datasets:
        return dict(all_datasets)
    selected: dict[str, dict[str, Any]] = {}
    for name in datasets:
        if name not in all_datasets:
            raise KeyError(
                f"Dataset {name!r} not found in manifest. Available: {sorted(all_datasets)}"
            )
        selected[name] = all_datasets[name]
    return selected


def verify_datasets(
    manifest_path: Path,
    *,
    base_dir: Path,
    datasets: Sequence[str] | None = None,
) -> dict[str, list[str]]:
    """Verify local dataset files against pinned SHA-256 digests.

    Parameters
    ----------
    manifest_path : Path
        Path to the YAML dataset manifest.
    base_dir : Path
        Workspace root against which ``destination_dir`` entries resolve.
    datasets : Sequence of str or None, optional
        Optional subset of dataset IDs to verify; defaults to all manifest entries.

    Returns
    -------
    dict of str to list of str
        Mapping from dataset ID to verified file paths.

    Raises
    ------
    DatasetVerificationError
        If any required file is missing, lacks a pinned SHA-256 digest, or has
        a mismatched SHA-256 digest.
    """
    manifest = load_dataset_manifest(manifest_path)
    selected = _select_datasets(manifest, datasets)
    verified: dict[str, list[str]] = {}
    errors: list[str] = []

    for ds_name, ds_cfg in sorted(selected.items()):
        dest_dir = Path(ds_cfg.get("destination_dir", f"benchmarks/datasets/{ds_name}"))
        if not dest_dir.is_absolute():
            dest_dir = base_dir / dest_dir
        ds_verified: list[str] = []
        for entry in ds_cfg.get("files", []):
            filename = str(entry["filename"])
            required = bool(entry.get("required", True))
            expected_sha = str(entry.get("sha256") or "").strip().lower()
            target_path = dest_dir / filename

            if not target_path.is_file():
                if required:
                    errors.append(f"[{ds_name}] Missing required file: {target_path}")
                continue
            if not expected_sha:
                errors.append(f"[{ds_name}] Unpinned SHA-256 digest for {target_path}")
                continue
            actual_sha = compute_sha256(target_path)
            if actual_sha != expected_sha:
                errors.append(
                    f"[{ds_name}] SHA-256 mismatch for {target_path}: "
                    f"expected {expected_sha}, got {actual_sha}"
                )
                continue
            ds_verified.append(str(target_path))
        verified[ds_name] = ds_verified

    if errors:
        raise DatasetVerificationError(
            "Dataset integrity verification failed:\n  - " + "\n  - ".join(errors)
        )
    return verified


def _extract_tar_member(
    archive_path: Path, member_suffix: str, dest_path: Path
) -> None:
    """Safely extract a single regular file matching ``member_suffix`` from a tar archive."""
    norm_suffix = member_suffix.lstrip("./")
    with tarfile.open(archive_path, mode="r:*") as tf:
        matched = next(
            (
                m
                for m in tf.getmembers()
                if m.isfile() and m.name.lstrip("./").endswith(norm_suffix)
            ),
            None,
        )
        if matched is None:
            raise DatasetVerificationError(
                f"Archive {archive_path} does not contain regular member ending with "
                f"{member_suffix!r}."
            )
        stream = tf.extractfile(matched)
        if stream is None:
            raise DatasetVerificationError(
                f"Failed to read archive member {matched.name!r} from {archive_path}."
            )
        with stream, dest_path.open("wb") as out_handle:
            while chunk := stream.read(65536):
                out_handle.write(chunk)


def fetch_datasets(
    manifest_path: Path,
    *,
    base_dir: Path,
    datasets: Sequence[str] | None = None,
) -> dict[str, list[Path]]:
    """Download missing dataset files from pinned URLs and verify SHA-256 digests.

    Refuses to download unpinned files (empty ``sha256``) or entries marked
    ``acquisition: manual`` so corrupt archives or HTML pages are never written
    onto target dataset paths.

    Parameters
    ----------
    manifest_path : Path
        Path to the YAML dataset manifest.
    base_dir : Path
        Workspace root against which ``destination_dir`` entries resolve.
    datasets : Sequence of str or None, optional
        Optional subset of dataset IDs to fetch; defaults to all manifest entries.

    Returns
    -------
    dict of str to list of Path
        Mapping from dataset ID to local file paths present after fetch.

    Raises
    ------
    DatasetVerificationError
        If a file requires manual acquisition, lacks a pinned SHA-256 digest,
        or fails SHA-256 verification (temporary downloads are removed).
    """
    manifest = load_dataset_manifest(manifest_path)
    selected = _select_datasets(manifest, datasets)
    fetched: dict[str, list[Path]] = {}

    for ds_name, ds_cfg in sorted(selected.items()):
        dest_dir = Path(ds_cfg.get("destination_dir", f"benchmarks/datasets/{ds_name}"))
        if not dest_dir.is_absolute():
            dest_dir = base_dir / dest_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        ds_paths: list[Path] = []
        for entry in ds_cfg.get("files", []):
            filename = str(entry["filename"])
            url = str(entry.get("url") or "").strip()
            expected_sha = str(entry.get("sha256") or "").strip().lower()
            acquisition = str(entry.get("acquisition") or "direct").strip().lower()
            archive_member = str(entry.get("archive_member") or "").strip()
            notes = str(entry.get("notes") or "").strip()
            target_path = dest_dir / filename
            if not target_path.is_file():
                if acquisition == "manual":
                    detail = f" {notes}" if notes else ""
                    raise DatasetVerificationError(
                        f"[{ds_name}] '{filename}' requires manual acquisition from {url}.{detail}"
                    )
                if not expected_sha:
                    raise DatasetVerificationError(
                        f"[{ds_name}] Refusing to download '{filename}' without a pinned "
                        f"SHA-256 digest in {manifest_path}."
                    )
                if not url:
                    raise DatasetVerificationError(
                        f"[{ds_name}] Missing download URL for {filename}"
                    )
                tmp_path = target_path.with_suffix(f"{target_path.suffix}.part")
                extracted_tmp = target_path.with_suffix(
                    f"{target_path.suffix}.extracted.tmp"
                )
                try:
                    urllib.request.urlretrieve(url, tmp_path)
                    candidate_path = tmp_path
                    if acquisition == "tar_extract" or archive_member:
                        if not archive_member:
                            raise DatasetVerificationError(
                                f"[{ds_name}] 'tar_extract' entry '{filename}' requires "
                                "'archive_member'."
                            )
                        _extract_tar_member(tmp_path, archive_member, extracted_tmp)
                        candidate_path = extracted_tmp
                    actual_sha = compute_sha256(candidate_path)
                    if actual_sha != expected_sha:
                        raise DatasetVerificationError(
                            f"[{ds_name}] Downloaded file {filename} failed SHA-256: "
                            f"expected {expected_sha}, got {actual_sha}"
                        )
                    candidate_path.replace(target_path)
                finally:
                    tmp_path.unlink(missing_ok=True)
                    extracted_tmp.unlink(missing_ok=True)
            ds_paths.append(target_path)
        fetched[ds_name] = ds_paths

    verify_datasets(manifest_path, base_dir=base_dir, datasets=datasets)
    return fetched


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``fetch_datasets.py``."""
    parser = argparse.ArgumentParser(
        description="Fetch and SHA-256-verify reproducible benchmark datasets."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Path to datasets.yaml manifest.",
    )
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=DEFAULT_BASE_DIR,
        help="Base directory for resolving relative destination_dir paths.",
    )
    parser.add_argument(
        "--dataset",
        action="append",
        dest="datasets",
        default=None,
        help="Dataset ID to target (repeatable; default: all).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify local dataset files against pinned SHA-256 checksums.",
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Download missing dataset files before verifying checksums.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run ``fetch_datasets.py`` CLI and return exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.fetch:
            fetched = fetch_datasets(
                args.manifest, base_dir=args.base_dir, datasets=args.datasets
            )
            print(
                json.dumps(
                    {k: [str(p) for p in v] for k, v in fetched.items()},
                    indent=2,
                )
            )
            return 0
        if args.verify or not args.fetch:
            verified = verify_datasets(
                args.manifest, base_dir=args.base_dir, datasets=args.datasets
            )
            print(json.dumps(verified, indent=2))
            return 0
    except (
        DatasetVerificationError,
        FileNotFoundError,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
