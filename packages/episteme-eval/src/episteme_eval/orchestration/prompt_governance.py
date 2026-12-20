"""Governed prompt adaptation, YAML bundle verification, and pre-flight lock checks.

Implements pure ``episteme-eval`` core governance for ``ISSUE-182`` with zero
``episteme_pipeline`` imports:

- Canonical frozen domain-neutral prompt bundle discovery and verification for
  ``zero_tuning_schema_only``.
- Per-benchmark ``prompt_bundle.yaml`` and ``few_shots_dev.yaml`` loading with
  strict ``source_split in {"train", "dev"}`` validation.
- Deterministic SHA-256 fingerprint parity matching
  ``YamlBundlePromptProvider`` and ``DomainNeutralPromptProvider``.
- Pre-flight ``prompt_lock.json`` validation enforcing regime invariants,
  Episteme and Tier-1 baseline fingerprint lock consistency, and strict
  disjointness between few-shot ``doc_id``s and target ``test`` splits.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any, cast

import yaml
from episteme_contracts.evaluation import (
    BenchmarkRunManifestConfig,
    FewShotExemplar,
    PromptLockManifest,
    PromptRegime,
    compute_baseline_parity_fp,
    compute_episteme_prompt_fp,
)
from episteme_contracts.fingerprint import stable_fingerprint
from pydantic import BaseModel, ConfigDict, Field

from episteme_eval.baselines.tier1_same_backbone import (
    compute_flat_openie_prompt_fingerprint,
    compute_single_pass_prompt_fingerprint,
)

CANONICAL_DOMAIN_NEUTRAL_PROFILE = "prompts_domain_neutral"
CANONICAL_DOMAIN_NEUTRAL_RELPATH = Path("benchmarks/shared/prompts_domain_neutral.yaml")
_ALLOWED_FEW_SHOT_SPLITS = frozenset({"train", "dev"})
_VALID_PROMPT_REGIMES = frozenset({"zero_tuning_schema_only", "dev_adapted_prompt"})


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text to ``path`` via sibling temporary file replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(path)


def _resolve_relative_path(raw_path: str | Path, base_dir: Path | None) -> Path:
    """Resolve ``raw_path`` relative to ``base_dir`` when not already absolute."""
    path = Path(raw_path)
    if path.is_absolute() or base_dir is None:
        return path
    return base_dir / path


def _exemplar_parity_key(exemplar: FewShotExemplar) -> tuple[str, str, str, str]:
    """Return canonical content-addressed parity key for a :class:`FewShotExemplar`."""
    return (
        exemplar.source_split,
        exemplar.doc_id,
        exemplar.input_text,
        stable_fingerprint(exemplar.expected_output),
    )


def _structured_bundle_fingerprint_payload(
    *,
    name: str,
    version: str,
    label: str,
    provider: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Build fingerprint dict matching ``StructuredPromptBundle.fingerprint()``."""
    return {
        "class": "StructuredPromptBundle",
        "name": str(payload.get("name", name)),
        "version": str(payload["version"])
        if payload.get("version") is not None
        else str(version),
        "label": str(payload.get("label", label)),
        "provider": str(payload.get("provider", provider)),
        "direct_template": str(payload.get("direct_template", "")),
        "reasoning_template": payload.get("reasoning_template"),
        "format_template": payload.get("format_template"),
        "gleaning_template": payload.get("gleaning_template"),
        "decision_template": payload.get("decision_template"),
        "decision_criteria": payload.get("decision_criteria"),
        "metadata": dict(payload["metadata"])
        if isinstance(payload.get("metadata"), Mapping)
        else {},
    }


def _compute_yaml_bundle_content_fingerprint(
    *,
    profile_name: str,
    version: str,
    prompt_regime: str | None,
    defaults: Mapping[str, Any],
    bundles: Mapping[str, Mapping[str, Any]],
    episteme_task_framing: str | None = None,
    baseline_task_framing: str | None = None,
    baseline_prompt_template: str | None = None,
    baseline_openie_prompt_template: str | None = None,
) -> str:
    """Compute SHA-256 digest matching ``YamlBundlePromptProvider`` content hash."""
    payload: dict[str, Any] = {
        "class": "YamlBundlePromptProvider",
        "profile_name": profile_name,
        "version": version,
        "prompt_regime": prompt_regime,
        "defaults": dict(sorted(defaults.items())),
        "bundles": {
            name: stable_fingerprint(
                _structured_bundle_fingerprint_payload(
                    name=name,
                    version=version,
                    label=profile_name,
                    provider="yaml_bundle",
                    payload=bundle_payload,
                )
            )
            for name, bundle_payload in sorted(bundles.items())
        },
    }
    if any(
        val is not None
        for val in (
            episteme_task_framing,
            baseline_task_framing,
            baseline_prompt_template,
            baseline_openie_prompt_template,
        )
    ):
        payload["adaptation"] = {
            "episteme_task_framing": episteme_task_framing,
            "baseline_task_framing": baseline_task_framing,
            "baseline_prompt_template": baseline_prompt_template,
            "baseline_openie_prompt_template": baseline_openie_prompt_template,
        }
    return stable_fingerprint(payload)


def _compute_domain_neutral_compat_fingerprint(
    *,
    profile_name: str,
    version: str,
    bundles: Mapping[str, Mapping[str, Any]],
) -> str:
    """Compute canonical ``DomainNeutralPromptProvider`` parity digest."""
    return stable_fingerprint(
        {
            "class": "DomainNeutralPromptProvider",
            "profile_name": profile_name,
            "version": version,
            "bundles": {
                name: stable_fingerprint(
                    _structured_bundle_fingerprint_payload(
                        name=name,
                        version=version,
                        label="frozen",
                        provider=CANONICAL_DOMAIN_NEUTRAL_PROFILE,
                        payload={
                            **payload,
                            "provider": CANONICAL_DOMAIN_NEUTRAL_PROFILE,
                            "label": "frozen",
                        },
                    )
                )
                for name, payload in sorted(bundles.items())
            },
        }
    )


def compute_yaml_bundle_fingerprint(
    *,
    profile_name: str,
    version: str,
    prompt_regime: str | None,
    defaults: Mapping[str, Any],
    bundles: Mapping[str, Mapping[str, Any]],
    episteme_task_framing: str | None = None,
    baseline_task_framing: str | None = None,
    baseline_prompt_template: str | None = None,
    baseline_openie_prompt_template: str | None = None,
) -> str:
    """Compute deterministic SHA-256 digest for a multi-bundle YAML prompt manifest.

    Parameters
    ----------
    profile_name : str
        Profile identifier declared in the YAML manifest.
    version : str
        Semantic version string of the prompt bundle.
    prompt_regime : str or None
        Declared prompt regime literal, if present.
    defaults : Mapping of str to Any
        Default pipeline configuration flags bundled with the profile.
    bundles : Mapping of str to Mapping of str to Any
        Mapping from canonical prompt bundle name to template payload dictionary.
    episteme_task_framing : str or None, optional
        Optional top-level task-framing instructions for Episteme.
    baseline_task_framing : str or None, optional
        Optional top-level equivalent task-framing instructions for Tier-1 baselines.
    baseline_prompt_template : str or None, optional
        Optional Tier-1 ``SinglePassStructuredLLMBaseline`` prompt template override.
    baseline_openie_prompt_template : str or None, optional
        Optional Tier-1 ``FlatLLMOpenIEBaseline`` prompt template override.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest matching
        ``YamlBundlePromptProvider``.
    """
    return _compute_yaml_bundle_content_fingerprint(
        profile_name=profile_name,
        version=version,
        prompt_regime=prompt_regime,
        defaults=defaults,
        bundles=bundles,
        episteme_task_framing=episteme_task_framing,
        baseline_task_framing=baseline_task_framing,
        baseline_prompt_template=baseline_prompt_template,
        baseline_openie_prompt_template=baseline_openie_prompt_template,
    )


def find_canonical_domain_neutral_bundle_path(
    base_dir: Path | None = None,
    explicit_path: Path | None = None,
) -> Path | None:
    """Locate ``benchmarks/shared/prompts_domain_neutral.yaml`` deterministically.

    Parameters
    ----------
    base_dir : Path or None, optional
        Optional benchmark directory whose ancestors are searched first.
    explicit_path : Path or None, optional
        Optional explicit filesystem path checked before searching ancestors.

    Returns
    -------
    Path or None
        Resolved path to ``prompts_domain_neutral.yaml``, or ``None`` if absent.
    """
    if explicit_path is not None:
        candidate = explicit_path.resolve()
        return candidate if candidate.is_file() else None

    search_roots: list[Path] = []
    if base_dir is not None:
        resolved_base = base_dir.resolve()
        search_roots.append(resolved_base)
        search_roots.extend(list(resolved_base.parents)[:5])

    module_path = Path(__file__).resolve()
    search_roots.extend(list(module_path.parents)[:6])

    seen: set[Path] = set()
    for root in search_roots:
        if root in seen:
            continue
        seen.add(root)
        candidate = root / CANONICAL_DOMAIN_NEUTRAL_RELPATH
        if candidate.is_file():
            return candidate
    return None


class LoadedPromptBundle(BaseModel):
    """Validated multi-bundle YAML prompt manifest loaded without ``episteme_pipeline``.

    Attributes
    ----------
    profile_name : str
        Profile identifier declared in the YAML file.
    version : str
        Profile version string.
    prompt_regime : PromptRegime or None, optional
        Declared prompt regime literal, if present.
    bundle_fingerprint : str
        Verified 64-character SHA-256 digest of the bundle.
    defaults : dict of str to Any, optional
        Optional default pipeline flags declared by the bundle.
    bundles : dict of str to dict of str to Any, optional
        Loaded template payload dictionaries keyed by canonical prompt name.
    episteme_task_framing : str or None, optional
        Optional top-level task-framing instructions for Episteme.
    baseline_task_framing : str or None, optional
        Optional top-level equivalent task-framing instructions for Tier-1 baselines.
    baseline_prompt_template : str or None, optional
        Optional Tier-1 ``SinglePassStructuredLLMBaseline`` prompt template override.
    baseline_openie_prompt_template : str or None, optional
        Optional Tier-1 ``FlatLLMOpenIEBaseline`` prompt template override.
    source_path : str or None, optional
        Filesystem path from which the bundle was loaded.
    """

    model_config = ConfigDict(frozen=True)

    profile_name: str
    version: str
    prompt_regime: PromptRegime | None = None
    bundle_fingerprint: str
    defaults: dict[str, Any] = Field(default_factory=dict)
    bundles: dict[str, dict[str, Any]] = Field(default_factory=dict)
    episteme_task_framing: str | None = None
    baseline_task_framing: str | None = None
    baseline_prompt_template: str | None = None
    baseline_openie_prompt_template: str | None = None
    source_path: str | None = None


def load_prompt_bundle_yaml(path: str | Path) -> LoadedPromptBundle:
    """Load and cryptographically verify a multi-bundle YAML prompt manifest.

    Parameters
    ----------
    path : str or Path
        Filesystem path to the YAML prompt bundle file.

    Returns
    -------
    LoadedPromptBundle
        Parsed and fingerprint-verified prompt bundle metadata and templates.

    Raises
    ------
    FileNotFoundError
        If ``path`` does not exist.
    TypeError
        If the YAML root or ``bundles`` entry is not a mapping.
    ValueError
        If ``prompt_regime`` is unrecognized or the declared
        ``bundle_fingerprint`` does not match the loaded content.
    """
    bundle_path = Path(path).resolve()
    if not bundle_path.is_file():
        raise FileNotFoundError(f"YAML prompt bundle file not found: {bundle_path}")

    raw = yaml.safe_load(bundle_path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise TypeError(
            f"Expected YAML mapping in {bundle_path}, got {type(raw).__name__}."
        )
    bundles_raw = raw.get("bundles")
    if not isinstance(bundles_raw, Mapping):
        raise TypeError(
            f"YAML prompt bundle {bundle_path} must define a 'bundles' mapping."
        )

    profile_name = str(raw.get("profile_name") or bundle_path.stem)
    version = str(raw.get("version") or "1.0.0")
    raw_regime = raw.get("prompt_regime")
    prompt_regime: PromptRegime | None = None
    if raw_regime is not None:
        regime_str = str(raw_regime).strip()
        if regime_str not in _VALID_PROMPT_REGIMES:
            raise ValueError(
                f"YAML prompt bundle {bundle_path} declares unsupported "
                f"prompt_regime {regime_str!r}; expected one of "
                f"{sorted(_VALID_PROMPT_REGIMES)}."
            )
        prompt_regime = cast(PromptRegime, regime_str)

    defaults = dict(raw["defaults"]) if isinstance(raw.get("defaults"), Mapping) else {}
    bundles: dict[str, dict[str, Any]] = {
        str(name): dict(payload)
        for name, payload in bundles_raw.items()
        if isinstance(payload, Mapping)
    }

    def _opt_str(key: str) -> str | None:
        """Return stripped string value for ``key`` from ``raw``, or ``None``."""
        val = raw.get(key)
        if val is None:
            return None
        text = str(val).strip()
        return text or None

    ep_framing = _opt_str("episteme_task_framing")
    bl_framing = _opt_str("baseline_task_framing")
    bl_prompt_tpl = _opt_str("baseline_prompt_template")
    bl_openie_tpl = _opt_str("baseline_openie_prompt_template")
    has_adaptation_fields = any(
        val is not None
        for val in (ep_framing, bl_framing, bl_prompt_tpl, bl_openie_tpl)
    )

    computed_fp = _compute_yaml_bundle_content_fingerprint(
        profile_name=profile_name,
        version=version,
        prompt_regime=prompt_regime,
        defaults=defaults,
        bundles=bundles,
        episteme_task_framing=ep_framing,
        baseline_task_framing=bl_framing,
        baseline_prompt_template=bl_prompt_tpl,
        baseline_openie_prompt_template=bl_openie_tpl,
    )
    declared_raw = raw.get("bundle_fingerprint")
    if declared_raw:
        declared_fp = str(declared_raw).strip()
        valid_fps = {computed_fp}
        if (
            profile_name == CANONICAL_DOMAIN_NEUTRAL_PROFILE
            and not has_adaptation_fields
        ):
            valid_fps.add(
                _compute_domain_neutral_compat_fingerprint(
                    profile_name=profile_name,
                    version=version,
                    bundles=bundles,
                )
            )
        if declared_fp not in valid_fps:
            raise ValueError(
                f"YAML prompt bundle {bundle_path} declared bundle_fingerprint "
                f"{declared_fp!r} does not match loaded templates/defaults/adaptation."
            )
        verified_fp = declared_fp
    else:
        verified_fp = computed_fp

    return LoadedPromptBundle(
        profile_name=profile_name,
        version=version,
        prompt_regime=prompt_regime,
        bundle_fingerprint=verified_fp,
        defaults=defaults,
        bundles=bundles,
        episteme_task_framing=ep_framing,
        baseline_task_framing=bl_framing,
        baseline_prompt_template=bl_prompt_tpl,
        baseline_openie_prompt_template=bl_openie_tpl,
        source_path=str(bundle_path),
    )


def load_canonical_domain_neutral_bundle(
    base_dir: Path | None = None,
    explicit_path: Path | None = None,
) -> LoadedPromptBundle:
    """Load and verify the canonical frozen ``prompts_domain_neutral.yaml`` bundle.

    Parameters
    ----------
    base_dir : Path or None, optional
        Optional benchmark directory whose ancestors are searched.
    explicit_path : Path or None, optional
        Optional explicit path to ``prompts_domain_neutral.yaml``.

    Returns
    -------
    LoadedPromptBundle
        Verified canonical domain-neutral bundle.

    Raises
    ------
    FileNotFoundError
        If ``prompts_domain_neutral.yaml`` cannot be located.
    ValueError
        If the located file does not declare the canonical profile name and
        ``zero_tuning_schema_only`` regime.
    """
    path = find_canonical_domain_neutral_bundle_path(
        base_dir=base_dir,
        explicit_path=explicit_path,
    )
    if path is None:
        raise FileNotFoundError(
            f"Canonical domain-neutral prompt bundle not found "
            f"(expected {CANONICAL_DOMAIN_NEUTRAL_RELPATH})."
        )
    loaded = load_prompt_bundle_yaml(path)
    if loaded.profile_name != CANONICAL_DOMAIN_NEUTRAL_PROFILE:
        raise ValueError(
            f"Canonical bundle {path} has unexpected profile_name "
            f"{loaded.profile_name!r}; expected {CANONICAL_DOMAIN_NEUTRAL_PROFILE!r}."
        )
    if loaded.prompt_regime != "zero_tuning_schema_only":
        raise ValueError(
            f"Canonical bundle {path} must declare "
            f"prompt_regime='zero_tuning_schema_only', got {loaded.prompt_regime!r}."
        )
    if any(
        val is not None
        for val in (
            loaded.episteme_task_framing,
            loaded.baseline_task_framing,
            loaded.baseline_prompt_template,
            loaded.baseline_openie_prompt_template,
        )
    ):
        raise ValueError(
            f"Canonical bundle {path} forbids top-level task framing or "
            "baseline prompt overrides."
        )
    return loaded


def load_few_shots_yaml(path: str | Path) -> tuple[FewShotExemplar, ...]:
    """Load and validate train/dev few-shot exemplars from a YAML file.

    Accepts either a top-level YAML list of exemplar objects or a YAML mapping
    containing an ``exemplars`` or ``few_shots`` list (with an optional
    top-level ``source_split`` default). Rejects ``"test"`` splits immediately.

    Parameters
    ----------
    path : str or Path
        Filesystem path to the few-shot YAML file.

    Returns
    -------
    tuple of FewShotExemplar
        Validated immutable few-shot exemplars.

    Raises
    ------
    FileNotFoundError
        If ``path`` does not exist.
    TypeError
        If the YAML root structure is invalid.
    ValueError
        If ``source_split`` is forbidden (e.g., ``"test"``) or the file
        contains zero exemplars.
    """
    few_shots_path = Path(path).resolve()
    if not few_shots_path.is_file():
        raise FileNotFoundError(f"Few-shot exemplar file not found: {few_shots_path}")

    raw = yaml.safe_load(few_shots_path.read_text(encoding="utf-8"))
    default_split: str | None = None
    items_raw: Any
    if isinstance(raw, list):
        items_raw = raw
    elif isinstance(raw, Mapping):
        if raw.get("source_split") is not None:
            default_split = str(raw["source_split"]).strip()
            if default_split not in _ALLOWED_FEW_SHOT_SPLITS:
                raise ValueError(
                    f"Test-split leakage detected: few-shots file {few_shots_path} "
                    f"declares forbidden source_split {default_split!r} "
                    f"(allowed: {sorted(_ALLOWED_FEW_SHOT_SPLITS)})."
                )
        if "exemplars" in raw:
            items_raw = raw["exemplars"]
        elif "few_shots" in raw:
            items_raw = raw["few_shots"]
        else:
            raise TypeError(
                f"Few-shots YAML mapping {few_shots_path} must contain an "
                "'exemplars' or 'few_shots' list."
            )
    else:
        raise TypeError(
            f"Expected YAML list or mapping in {few_shots_path}, "
            f"got {type(raw).__name__}."
        )

    if not isinstance(items_raw, list) or not items_raw:
        raise ValueError(
            f"Few-shots YAML file {few_shots_path} must contain at least one exemplar."
        )

    exemplars: list[FewShotExemplar] = []
    for idx, entry in enumerate(items_raw):
        if not isinstance(entry, Mapping):
            raise TypeError(
                f"Few-shot exemplar #{idx} in {few_shots_path} must be a mapping, "
                f"got {type(entry).__name__}."
            )
        merged = dict(entry)
        if "source_split" not in merged and default_split is not None:
            merged["source_split"] = default_split
        raw_split = merged.get("source_split")
        if (
            raw_split is not None
            and str(raw_split).strip() not in _ALLOWED_FEW_SHOT_SPLITS
        ):
            raise ValueError(
                f"Test-split leakage detected: few-shot exemplar #{idx} in "
                f"{few_shots_path} has forbidden source_split {raw_split!r} "
                f"(allowed: {sorted(_ALLOWED_FEW_SHOT_SPLITS)})."
            )
        exemplars.append(FewShotExemplar.model_validate(merged))

    return tuple(exemplars)


def _load_baseline_bundle_payload(
    path: Path,
) -> tuple[str | None, str | None, str | None]:
    """Load optional Tier-1 baseline prompt overrides from YAML or plain text."""
    if not path.is_file():
        raise FileNotFoundError(f"Baseline prompt bundle file not found: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() not in {".yaml", ".yml", ".json"}:
        stripped = text.strip()
        return (stripped or None), None, None

    raw = yaml.safe_load(text)
    if not isinstance(raw, Mapping):
        raise TypeError(
            f"Expected mapping in baseline prompt bundle {path}, "
            f"got {type(raw).__name__}."
        )

    def _opt(value: Any) -> str | None:
        """Return stripped string value or ``None`` when empty or missing."""
        if value is None:
            return None
        s = str(value).strip()
        return s or None

    direct_tpl = _opt(raw.get("baseline_prompt_template")) or _opt(
        raw.get("direct_template")
    )
    openie_tpl = _opt(raw.get("baseline_openie_prompt_template"))
    framing = _opt(raw.get("baseline_task_framing")) or _opt(raw.get("task_framing"))

    bundles_raw = raw.get("bundles")
    if isinstance(bundles_raw, Mapping):
        sp_entry = bundles_raw.get("single_pass")
        if direct_tpl is None and isinstance(sp_entry, Mapping):
            direct_tpl = _opt(sp_entry.get("direct_template"))
        openie_entry = bundles_raw.get("flat_openie")
        if openie_tpl is None and isinstance(openie_entry, Mapping):
            openie_tpl = _opt(openie_entry.get("direct_template"))
    return direct_tpl, openie_tpl, framing


class ResolvedPromptGovernance(BaseModel):
    """Hydrated prompt regime, templates, exemplars, and pre-flight lock record.

    Attributes
    ----------
    manifest_config : BenchmarkRunManifestConfig
        Hydrated and validated benchmark manifest carrying resolved framing,
        exemplars, and SHA-256 prompt fingerprints.
    prompt_lock : PromptLockManifest
        Validated pre-test prompt lock manifest ready for serialization.
    episteme_bundle : LoadedPromptBundle or None, optional
        Verified Episteme YAML prompt bundle when loaded from disk.
    baseline_prompt_template : str or None, optional
        Optional Tier-1 ``SinglePassStructuredLLMBaseline`` template override.
    baseline_openie_prompt_template : str or None, optional
        Optional Tier-1 ``FlatLLMOpenIEBaseline`` template override.
    few_shot_exemplars : tuple of FewShotExemplar, optional
        Identical train/dev few-shot exemplars bound to Episteme and baselines.
    episteme_prompt_fp : str
        Resolved SHA-256 fingerprint for the Episteme prompt configuration.
    baseline_prompt_fp : str or None, optional
        Resolved SHA-256 parity fingerprint for the paired Tier-1 baseline inputs.
    baseline_prompt_fps : dict of str to str, optional
        Exact per-baseline-class SHA-256 prompt fingerprints matching
        ``SinglePassStructuredLLMBaseline`` and ``FlatLLMOpenIEBaseline``.
    """

    model_config = ConfigDict(frozen=True)

    manifest_config: BenchmarkRunManifestConfig
    prompt_lock: PromptLockManifest
    episteme_bundle: LoadedPromptBundle | None = None
    baseline_prompt_template: str | None = None
    baseline_openie_prompt_template: str | None = None
    few_shot_exemplars: tuple[FewShotExemplar, ...] = ()
    episteme_prompt_fp: str
    baseline_prompt_fp: str | None = None
    baseline_prompt_fps: dict[str, str] = Field(default_factory=dict)


def validate_prompt_lock_preflight(
    lock: PromptLockManifest,
    manifest_config: BenchmarkRunManifestConfig,
    test_doc_ids: Collection[str],
    *,
    expected_episteme_prompt_fp: str | None = None,
    expected_baseline_prompt_fp: str | None = None,
    system_episteme_fps: Mapping[str, str] | None = None,
    system_baseline_fps: Mapping[str, str] | None = None,
    system_baseline_classes: Mapping[str, str] | None = None,
) -> None:
    """Validate ``lock`` against manifest, system fingerprints, and ``test_doc_ids``.

    Parameters
    ----------
    lock : PromptLockManifest
        Pre-test prompt lock contract loaded from ``prompt_lock.json`` or built
        from the manifest.
    manifest_config : BenchmarkRunManifestConfig
        Active benchmark manifest configuration.
    test_doc_ids : Collection of str
        Document identifiers belonging to the target evaluation/test split.
    expected_episteme_prompt_fp : str or None, optional
        Expected Episteme bundle SHA-256 fingerprint to verify against ``lock``.
    expected_baseline_prompt_fp : str or None, optional
        Expected Tier-1 baseline SHA-256 fingerprint to verify against ``lock``.
    system_episteme_fps : Mapping of str to str or None, optional
        Per-pipeline ``system_id -> prompt_fingerprint`` mapping to verify.
    system_baseline_fps : Mapping of str to str or None, optional
        Per-baseline ``system_id -> prompt_fingerprint`` mapping to verify.
    system_baseline_classes : Mapping of str to str or None, optional
        Optional ``system_id -> baseline class name`` mapping used to look up
        per-class digests in ``lock.baseline_prompt_fps``.

    Raises
    ------
    ValueError
        If regime, fingerprints, or few-shot provenance drift from ``lock``,
        or if any few-shot ``doc_id`` overlaps ``test_doc_ids``.
    """
    if lock.prompt_regime != manifest_config.prompt_regime:
        raise ValueError(
            f"PromptLockManifest regime {lock.prompt_regime!r} does not match "
            f"BenchmarkRunManifestConfig regime {manifest_config.prompt_regime!r}."
        )

    manifest_config.validate_no_test_leakage(test_doc_ids)
    lock.validate_against_test_split(test_doc_ids)

    if (
        expected_episteme_prompt_fp is not None
        and lock.episteme_prompt_fp != expected_episteme_prompt_fp
    ):
        raise ValueError(
            f"Prompt lock drift: episteme_prompt_fp mismatch "
            f"(lock={lock.episteme_prompt_fp!r} vs "
            f"expected={expected_episteme_prompt_fp!r})."
        )

    if system_episteme_fps:
        for sys_id, fp in sorted(system_episteme_fps.items()):
            if fp != lock.episteme_prompt_fp:
                raise ValueError(
                    f"Prompt lock drift: pipeline system {sys_id!r} prompt fingerprint "
                    f"{fp!r} does not match locked episteme_prompt_fp "
                    f"{lock.episteme_prompt_fp!r}."
                )

    if (
        expected_baseline_prompt_fp is not None
        and lock.baseline_prompt_fp is not None
        and lock.baseline_prompt_fp != expected_baseline_prompt_fp
    ):
        raise ValueError(
            f"Prompt lock drift: baseline_prompt_fp mismatch "
            f"(lock={lock.baseline_prompt_fp!r} vs "
            f"expected={expected_baseline_prompt_fp!r})."
        )

    if system_baseline_fps:
        allowed_bl_fps = set(lock.baseline_prompt_fps.values())
        for sys_id, fp in sorted(system_baseline_fps.items()):
            if sys_id in lock.baseline_prompt_fps:
                expected_fp = lock.baseline_prompt_fps[sys_id]
                if fp != expected_fp:
                    raise ValueError(
                        f"Prompt lock drift: baseline system {sys_id!r} prompt "
                        f"fingerprint {fp!r} does not match locked "
                        f"baseline_prompt_fps[{sys_id!r}] {expected_fp!r}."
                    )
                continue
            cls_name = (
                system_baseline_classes.get(sys_id)
                if system_baseline_classes is not None
                else None
            )
            if cls_name is not None and cls_name in lock.baseline_prompt_fps:
                expected_fp = lock.baseline_prompt_fps[cls_name]
                if fp != expected_fp:
                    raise ValueError(
                        f"Prompt lock drift: baseline system {sys_id!r} ({cls_name}) "
                        f"prompt fingerprint {fp!r} does not match locked "
                        f"baseline_prompt_fps[{cls_name!r}] {expected_fp!r}."
                    )
                continue
            if lock.baseline_prompt_fp is not None:
                if fp == lock.baseline_prompt_fp:
                    continue
                if cls_name is None and fp in allowed_bl_fps:
                    continue
                raise ValueError(
                    f"Prompt lock drift: baseline system {sys_id!r} prompt fingerprint "
                    f"{fp!r} does not match locked baseline_prompt_fp "
                    f"{lock.baseline_prompt_fp!r}."
                )

    if manifest_config.few_shot_exemplars:
        manifest_ids = {e.doc_id for e in manifest_config.few_shot_exemplars}
        lock_ids = set(lock.few_shot_doc_ids)
        if lock_ids != manifest_ids:
            raise ValueError(
                f"Prompt lock drift: few_shot_doc_ids mismatch "
                f"(lock={sorted(lock_ids)} vs manifest={sorted(manifest_ids)})."
            )


def resolve_prompt_governance(
    manifest_config: BenchmarkRunManifestConfig,
    *,
    base_dir: Path | None = None,
    prompt_lock: PromptLockManifest | None = None,
    canonical_neutral_bundle_path: Path | None = None,
    test_doc_ids: Collection[str] | None = None,
    fallback_episteme_prompt_fp: str | None = None,
    fallback_baseline_prompt_fp: str | None = None,
) -> ResolvedPromptGovernance:
    """Resolve, hydrate, and validate prompt bundles, few-shots, and lock manifest.

    In ``zero_tuning_schema_only``, verifies that any configured bundle matches
    the canonical frozen ``benchmarks/shared/prompts_domain_neutral.yaml``.
    In ``dev_adapted_prompt``, loads optional ``prompt_bundle.yaml``,
    ``baseline_prompt_bundle_path``, and ``few_shots_dev.yaml``, enforces
    identical dev/train exemplar parity across Episteme and Tier-1 baselines,
    and checks pre-flight lock consistency and test-split disjointness.

    Parameters
    ----------
    manifest_config : BenchmarkRunManifestConfig
        Benchmark manifest declaring ``prompt_regime`` and optional paths/inline fields.
    base_dir : Path or None, optional
        Base directory used to resolve relative bundle and few-shot paths.
    prompt_lock : PromptLockManifest or None, optional
        Optional pre-existing lock manifest verified against resolved hashes.
    canonical_neutral_bundle_path : Path or None, optional
        Optional override path to ``benchmarks/shared/prompts_domain_neutral.yaml``.
    test_doc_ids : Collection of str or None, optional
        Target test-split document IDs checked for strict few-shot disjointness.
    fallback_episteme_prompt_fp : str or None, optional
        Optional fallback Episteme prompt fingerprint (e.g., from pipeline spec).
    fallback_baseline_prompt_fp : str or None, optional
        Optional fallback Tier-1 baseline prompt fingerprint (e.g., from baseline spec).

    Returns
    -------
    ResolvedPromptGovernance
        Hydrated manifest, prompt lock, loaded bundle, baseline templates, and
        validated fingerprints.

    Raises
    ------
    ValueError
        If regime purity, frozen-bundle invariance, baseline parity, lock
        consistency, or test-split disjointness checks fail.
    """
    episteme_bundle: LoadedPromptBundle | None = None
    baseline_prompt_template: str | None = None
    baseline_openie_prompt_template: str | None = None

    if manifest_config.prompt_regime == "zero_tuning_schema_only":
        canonical_bundle: LoadedPromptBundle | None = None
        neutral_path = find_canonical_domain_neutral_bundle_path(
            base_dir=base_dir,
            explicit_path=canonical_neutral_bundle_path,
        )
        if neutral_path is not None:
            canonical_bundle = load_canonical_domain_neutral_bundle(
                explicit_path=neutral_path
            )

        if (
            manifest_config.prompt_bundle_path
            and manifest_config.prompt_bundle_path.strip()
        ):
            bundle_path = _resolve_relative_path(
                manifest_config.prompt_bundle_path, base_dir
            )
            episteme_bundle = load_prompt_bundle_yaml(bundle_path)
            if episteme_bundle.profile_name != CANONICAL_DOMAIN_NEUTRAL_PROFILE:
                raise ValueError(
                    f"zero_tuning_schema_only regime requires "
                    f"profile_name={CANONICAL_DOMAIN_NEUTRAL_PROFILE!r}, got "
                    f"{episteme_bundle.profile_name!r} in {bundle_path}."
                )
            if episteme_bundle.prompt_regime not in (None, "zero_tuning_schema_only"):
                raise ValueError(
                    f"zero_tuning_schema_only regime rejects bundle {bundle_path} "
                    f"with prompt_regime={episteme_bundle.prompt_regime!r}."
                )
            if (
                canonical_bundle is not None
                and episteme_bundle.bundle_fingerprint
                != canonical_bundle.bundle_fingerprint
            ):
                raise ValueError(
                    f"zero_tuning_schema_only frozen-prompt violation: {bundle_path} "
                    f"fingerprint {episteme_bundle.bundle_fingerprint!r} does not match "
                    f"canonical {canonical_bundle.bundle_fingerprint!r}."
                )
        else:
            episteme_bundle = canonical_bundle

        if (
            episteme_bundle is not None
            and manifest_config.episteme_prompt_fp
            and manifest_config.episteme_prompt_fp != episteme_bundle.bundle_fingerprint
        ):
            raise ValueError(
                f"Manifest episteme_prompt_fp {manifest_config.episteme_prompt_fp!r} "
                f"does not match frozen bundle fingerprint "
                f"{episteme_bundle.bundle_fingerprint!r}."
            )

        ep_fp = (
            manifest_config.episteme_prompt_fp
            or (episteme_bundle.bundle_fingerprint if episteme_bundle else None)
            or fallback_episteme_prompt_fp
        )
        if not ep_fp:
            raise ValueError(
                "Could not resolve episteme_prompt_fp for zero_tuning_schema_only "
                "manifest."
            )
        bl_fps: dict[str, str] = {
            "SinglePassStructuredLLMBaseline": compute_single_pass_prompt_fingerprint(),
            "FlatLLMOpenIEBaseline": compute_flat_openie_prompt_fingerprint(),
        }
        bl_fp = manifest_config.baseline_prompt_fp or fallback_baseline_prompt_fp
        hydrated_manifest = BenchmarkRunManifestConfig.model_validate(
            {
                **manifest_config.model_dump(mode="python"),
                "prompt_profile_name": manifest_config.prompt_profile_name
                or (
                    episteme_bundle.profile_name
                    if episteme_bundle is not None
                    else CANONICAL_DOMAIN_NEUTRAL_PROFILE
                ),
                "episteme_prompt_fp": ep_fp,
                "baseline_prompt_fp": bl_fp,
            }
        )
        few_shots: tuple[FewShotExemplar, ...] = ()
    else:
        if (
            manifest_config.prompt_bundle_path
            and manifest_config.prompt_bundle_path.strip()
        ):
            bundle_path = _resolve_relative_path(
                manifest_config.prompt_bundle_path, base_dir
            )
            episteme_bundle = load_prompt_bundle_yaml(bundle_path)
            if episteme_bundle.prompt_regime == "zero_tuning_schema_only":
                raise ValueError(
                    f"dev_adapted_prompt regime rejects frozen bundle {bundle_path} "
                    "declaring prompt_regime='zero_tuning_schema_only'."
                )
            baseline_prompt_template = episteme_bundle.baseline_prompt_template
            baseline_openie_prompt_template = (
                episteme_bundle.baseline_openie_prompt_template
            )

        bl_file_framing: str | None = None
        if (
            manifest_config.baseline_prompt_bundle_path
            and manifest_config.baseline_prompt_bundle_path.strip()
        ):
            bl_path = _resolve_relative_path(
                manifest_config.baseline_prompt_bundle_path, base_dir
            )
            file_sp_tpl, file_openie_tpl, bl_file_framing = (
                _load_baseline_bundle_payload(bl_path)
            )
            if file_sp_tpl is not None:
                baseline_prompt_template = file_sp_tpl
            if file_openie_tpl is not None:
                baseline_openie_prompt_template = file_openie_tpl

        ep_exemplars = manifest_config.few_shot_exemplars
        bl_exemplars = manifest_config.baseline_few_shot_exemplars
        if manifest_config.few_shots_path and manifest_config.few_shots_path.strip():
            fs_path = _resolve_relative_path(manifest_config.few_shots_path, base_dir)
            file_exemplars = load_few_shots_yaml(fs_path)
            if ep_exemplars:
                ep_keys = {_exemplar_parity_key(e) for e in ep_exemplars}
                file_keys = {_exemplar_parity_key(e) for e in file_exemplars}
                if ep_keys != file_keys:
                    raise ValueError(
                        f"Inline few_shot_exemplars conflict with few_shots_path "
                        f"{fs_path}."
                    )
            else:
                ep_exemplars = file_exemplars
                bl_exemplars = file_exemplars

        ep_framing = manifest_config.episteme_task_framing or (
            episteme_bundle.episteme_task_framing if episteme_bundle else None
        )
        bl_framing = (
            manifest_config.baseline_task_framing
            or bl_file_framing
            or (episteme_bundle.baseline_task_framing if episteme_bundle else None)
        )

        few_shots = ep_exemplars
        ep_fp = manifest_config.episteme_prompt_fp
        if not ep_fp:
            if episteme_bundle is not None or ep_framing or ep_exemplars:
                ep_fp = compute_episteme_prompt_fp(
                    bundle_fp=episteme_bundle.bundle_fingerprint
                    if episteme_bundle is not None
                    else None,
                    task_framing=ep_framing,
                    few_shots=ep_exemplars,
                )
            elif fallback_episteme_prompt_fp:
                ep_fp = fallback_episteme_prompt_fp
        if not ep_fp:
            raise ValueError(
                "Could not resolve episteme_prompt_fp for dev_adapted_prompt manifest."
            )

        bl_fps = {
            "SinglePassStructuredLLMBaseline": compute_single_pass_prompt_fingerprint(
                prompt_template=baseline_prompt_template,
                task_framing=bl_framing,
                few_shot_examples=bl_exemplars or None,
            ),
            "FlatLLMOpenIEBaseline": compute_flat_openie_prompt_fingerprint(
                prompt_template=baseline_openie_prompt_template,
                task_framing=bl_framing,
                few_shot_examples=bl_exemplars or None,
            ),
        }
        bl_fp = manifest_config.baseline_prompt_fp
        if not bl_fp:
            if (
                baseline_prompt_template is not None
                or baseline_openie_prompt_template is not None
                or bl_framing
                or bl_exemplars
            ):
                bl_fp = compute_baseline_parity_fp(
                    baseline_prompt_template=baseline_prompt_template,
                    baseline_openie_prompt_template=baseline_openie_prompt_template,
                    task_framing=bl_framing,
                    few_shots=bl_exemplars,
                )
            elif fallback_baseline_prompt_fp:
                bl_fp = fallback_baseline_prompt_fp
        if not bl_fp:
            raise ValueError(
                "dev_adapted_prompt regime requires a resolved baseline_prompt_fp "
                "for Tier-1 baseline parity."
            )

        hydrated_manifest = BenchmarkRunManifestConfig.model_validate(
            {
                **manifest_config.model_dump(mode="python"),
                "prompt_profile_name": manifest_config.prompt_profile_name
                or (
                    episteme_bundle.profile_name
                    if episteme_bundle is not None
                    else None
                ),
                "episteme_prompt_fp": ep_fp,
                "baseline_prompt_fp": bl_fp,
                "episteme_task_framing": ep_framing,
                "baseline_task_framing": bl_framing,
                "few_shot_exemplars": ep_exemplars,
                "baseline_few_shot_exemplars": bl_exemplars,
            }
        )

    doc_ids = tuple(test_doc_ids) if test_doc_ids is not None else ()
    if prompt_lock is not None:
        validate_prompt_lock_preflight(
            prompt_lock,
            hydrated_manifest,
            doc_ids,
            expected_episteme_prompt_fp=ep_fp,
            expected_baseline_prompt_fp=bl_fp,
        )
        resolved_lock = prompt_lock
    else:
        resolved_lock = hydrated_manifest.build_prompt_lock(
            episteme_prompt_fp=ep_fp,
            baseline_prompt_fp=bl_fp,
            baseline_prompt_fps=bl_fps,
        )
        if test_doc_ids is not None:
            hydrated_manifest.validate_no_test_leakage(doc_ids)
            resolved_lock.validate_against_test_split(doc_ids)

    return ResolvedPromptGovernance(
        manifest_config=hydrated_manifest,
        prompt_lock=resolved_lock,
        episteme_bundle=episteme_bundle,
        baseline_prompt_template=baseline_prompt_template,
        baseline_openie_prompt_template=baseline_openie_prompt_template,
        few_shot_exemplars=few_shots,
        episteme_prompt_fp=ep_fp,
        baseline_prompt_fp=bl_fp,
        baseline_prompt_fps=bl_fps,
    )


def write_prompt_lock(lock: PromptLockManifest, path: str | Path) -> Path:
    """Atomically write a :class:`PromptLockManifest` as ``prompt_lock.json``.

    Parameters
    ----------
    lock : PromptLockManifest
        Validated prompt lock record.
    path : str or Path
        Destination JSON file path.

    Returns
    -------
    Path
        Resolved destination path written to disk.
    """
    dest = Path(path).resolve()
    _atomic_write_text(dest, lock.model_dump_json(indent=2))
    return dest


def load_prompt_lock(path: str | Path) -> PromptLockManifest:
    """Load and validate a :class:`PromptLockManifest` from ``prompt_lock.json``.

    Parameters
    ----------
    path : str or Path
        Path to the JSON lock file.

    Returns
    -------
    PromptLockManifest
        Validated immutable prompt lock record.
    """
    lock_path = Path(path).resolve()
    return PromptLockManifest.model_validate_json(lock_path.read_text(encoding="utf-8"))


__all__ = [
    "CANONICAL_DOMAIN_NEUTRAL_PROFILE",
    "CANONICAL_DOMAIN_NEUTRAL_RELPATH",
    "LoadedPromptBundle",
    "ResolvedPromptGovernance",
    "compute_yaml_bundle_fingerprint",
    "find_canonical_domain_neutral_bundle_path",
    "load_canonical_domain_neutral_bundle",
    "load_few_shots_yaml",
    "load_prompt_bundle_yaml",
    "load_prompt_lock",
    "resolve_prompt_governance",
    "validate_prompt_lock_preflight",
    "write_prompt_lock",
]
