"""Protocols and utilities for component fingerprinting and discovery.

Grounding & Architecture:
- Adheres to the Composite Pattern and Structural Subtyping (typing.Protocol).
- Inspired by PyTorch's ``nn.Module`` sub-object discovery, recursively traversing
  injected components (engines, resolvers, extractors, classifiers, and models)
  without requiring manual registration dictionaries in phase runners.
- Eliminates invalidation blindspots by guaranteeing that dynamic/environmental
  component state is deterministically captured for run invalidation and phase reuse.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import fields, is_dataclass
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

_SimpleTypes = str | int | float | bool | type(None)


def _is_mock_object(val: Any) -> bool:
    """Return ``True`` when ``val`` is a ``unittest.mock`` test double without importing ``unittest``.

    Parameters
    ----------
    val : Any
        Candidate object to inspect via its MRO.

    Returns
    -------
    bool
        ``True`` if ``val`` inherits from ``unittest.mock.NonCallableMock``.
    """
    return any(
        cls.__module__ == "unittest.mock" and cls.__name__ == "NonCallableMock"
        for cls in type(val).__mro__
    )


def stable_fingerprint(value: Any) -> str:
    """Compute a deterministic SHA-256 hex digest for a JSON-serializable value.

    Parameters
    ----------
    value : Any
        JSON-serializable value (dict, list, tuple, primitive, or None).

    Returns
    -------
    str
        Lowercase hexadecimal SHA-256 digest of the canonical JSON payload.
    """
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_json_serializable(value: Any) -> bool:
    """Recursively check whether ``value`` is canonically JSON-serializable.

    Parameters
    ----------
    value : Any
        Candidate value to validate against primitive, sequence, and string-keyed
        dictionary constraints.

    Returns
    -------
    bool
        ``True`` if ``value`` can be canonically serialized by
        :func:`stable_fingerprint`, ``False`` otherwise.
    """
    if isinstance(value, _SimpleTypes):
        return True
    if isinstance(value, (list, tuple)):
        return all(is_json_serializable(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(k, str) and is_json_serializable(v) for k, v in value.items()
        )
    return False


logger = logging.getLogger(__name__)

_PRIMITIVE_TYPES = (int, float, str, bool, bytes, type(None), type)


@runtime_checkable
class Fingerprintable(Protocol):
    """Protocol for components that expose deterministic state for cache invalidation.

    Any computational unit, model adapter, decision engine, or extractor whose
    behavior affects pipeline outputs should satisfy this protocol by returning
    a JSON-serializable dictionary, list, or string representing its configuration,
    weights revision, or hyperparameters.
    """

    def fingerprint(self) -> Any:
        """Return a deterministic JSON-serializable representation of component state.

        Returns
        -------
        Any
            JSON-serializable dictionary, list, string, or primitive representing
            the component's identity, hyperparameters, and internal state.
        """
        ...


@runtime_checkable
class NonFingerprintable(Protocol):
    """Protocol for write-only sinks and telemetry objects excluded from fingerprinting.

    Write-only collaborators such as trajectory sinks or telemetry buffers must
    never alter run manifests or invalidate downstream phase caches when their
    internal buffers mutate.
    """

    def is_fingerprint_excluded(self) -> bool:
        """Return ``True`` if this object should be excluded from component fingerprinting.

        Returns
        -------
        bool
            ``True`` to exclude this object and its children from discovery and
            manifest hashing.
        """
        ...


class FingerprintExcluded:
    """Concrete mixin marking a write-only sink or telemetry helper as non-fingerprintable."""

    def is_fingerprint_excluded(self) -> bool:
        """Return ``True`` so discovery and hashing skip this instance.

        Returns
        -------
        bool
            Always ``True``.
        """
        return True


def is_fingerprint_excluded(val: Any) -> bool:
    """Return ``True`` when ``val`` opts out of fingerprinting via :class:`NonFingerprintable`.

    Checks primitives and ``unittest.mock`` test doubles first so mock objects
    do not fabricate a truthy ``is_fingerprint_excluded()`` attribute.

    Parameters
    ----------
    val : Any
        Candidate object to inspect.

    Returns
    -------
    bool
        ``True`` if ``val`` implements :class:`NonFingerprintable` and returns
        a truthy result from :meth:`NonFingerprintable.is_fingerprint_excluded`.
    """
    if val is None or isinstance(val, _PRIMITIVE_TYPES) or _is_mock_object(val):
        return False
    return isinstance(val, NonFingerprintable) and bool(val.is_fingerprint_excluded())


def is_component(val: Any, attr_name: str | None = None) -> bool:
    """Check if an object qualifies as a computational component for fingerprinting.

    Parameters
    ----------
    val : Any
        Candidate object to evaluate.
    attr_name : str or None, optional
        Attribute name under which the object is bound on its parent.

    Returns
    -------
    bool
        True if the object is an eligible component, False otherwise.
    """
    if val is None or isinstance(val, _PRIMITIVE_TYPES):
        return False

    if _is_mock_object(val):
        if attr_name in {"llm", "embedding_model", "cross_encoder"}:
            return True
        return "fingerprint" in vars(val) and callable(val.fingerprint)

    if is_fingerprint_excluded(val):
        return False

    # Explicit protocol conformance (structural typing)
    if isinstance(val, Fingerprintable):
        return callable(val.fingerprint)

    # Pydantic models (configs, schemas, data contracts) without explicit fingerprint are fingerprinted separately
    if isinstance(val, BaseModel):
        return False

    # External model bindings injected directly on runners
    return attr_name in {"llm", "embedding_model", "cross_encoder"}


def extract_public_attributes(root: Any) -> dict[str, Any]:
    """Extract non-private instance attributes from standard or slotted objects.

    Supports ``__dict__``-backed instances, ``@dataclass(slots=True)``
    instances, and plain ``__slots__`` classes without calling ``getattr``.

    Parameters
    ----------
    root : Any
        Object instance to inspect.

    Returns
    -------
    dict of str to Any
        Public attribute mapping.
    """
    attrs: dict[str, Any] = {}
    try:
        raw_dict = vars(root)
    except TypeError:
        raw_dict = None

    if isinstance(raw_dict, dict):
        for k, v in raw_dict.items():
            if isinstance(k, str) and not k.startswith("_"):
                attrs[k] = v

    root_type = type(root)
    candidate_names: list[str] = []
    seen_names: set[str] = set()

    if is_dataclass(root) and not isinstance(root, type):
        for dc_field in fields(root):
            name = dc_field.name
            if not name.startswith("_") and name not in seen_names:
                seen_names.add(name)
                candidate_names.append(name)

    for cls in root_type.__mro__:
        if "__slots__" not in cls.__dict__:
            continue
        raw_slots = cls.__dict__["__slots__"]
        slot_names = (raw_slots,) if isinstance(raw_slots, str) else raw_slots
        for slot in slot_names:
            if (
                isinstance(slot, str)
                and slot not in {"__dict__", "__weakref__"}
                and not slot.startswith("_")
                and slot not in seen_names
            ):
                seen_names.add(slot)
                candidate_names.append(slot)

    for name in candidate_names:
        if name in attrs:
            continue
        for cls in root_type.__mro__:
            if name not in cls.__dict__:
                continue
            descr = cls.__dict__[name]
            is_descriptor = any(
                "__get__" in descr_cls.__dict__ for descr_cls in type(descr).__mro__
            )
            if is_descriptor:
                try:
                    attrs[name] = descr.__get__(root, root_type)
                except AttributeError:
                    pass
            else:
                attrs[name] = descr
            break

    return attrs


_extract_public_attributes = extract_public_attributes


def find_components(
    root: Any,
    prefix: str = "",
    visited: set[int] | None = None,
) -> dict[str, Any]:
    """Recursively discover all computational components in an object graph.

    Traverses object attributes (including ``@dataclass(slots=True)`` fields),
    lists, and dictionaries using Depth-First Search (DFS) to build hierarchical
    dotted paths (e.g. ``global_extractor.reranker``), similar to PyTorch's
    ``named_modules()``.

    Parameters
    ----------
    root : Any
        Root object to introspect (e.g., a PhaseRunner instance or port bundle).
    prefix : str, default ""
        Current path prefix for hierarchical component keys.
    visited : set of int or None, default None
        Set of visited object memory IDs to avoid reference cycles.

    Returns
    -------
    dict of str to Any
        Mapping from dotted component path to the discovered component instance.
    """
    if visited is None:
        visited = set()

    if root is None or id(root) in visited:
        return {}

    if (
        isinstance(root, (_PRIMITIVE_TYPES, list, tuple, set, dict))
        or _is_mock_object(root)
        or is_fingerprint_excluded(root)
    ):
        return {}

    visited.add(id(root))
    discovered: dict[str, Any] = {}

    attrs = extract_public_attributes(root)

    for name, value in attrs.items():
        if value is None or is_fingerprint_excluded(value):
            continue

        full_path = f"{prefix}.{name}" if prefix else name

        if is_component(value, attr_name=name):
            discovered[full_path] = value

        if not isinstance(value, (list, tuple, dict)):
            discovered.update(find_components(value, prefix=full_path, visited=visited))
        elif isinstance(value, (list, tuple)):
            for i, item in enumerate(value):
                if is_fingerprint_excluded(item):
                    continue
                sub_path = f"{full_path}[{i}]"
                if is_component(item):
                    discovered[sub_path] = item
                discovered.update(
                    find_components(item, prefix=sub_path, visited=visited)
                )
        elif isinstance(value, dict):
            for k, item in value.items():
                if isinstance(k, str) and not k.startswith("_"):
                    if is_fingerprint_excluded(item):
                        continue
                    sub_path = f"{full_path}.{k}"
                    if is_component(item, attr_name=k):
                        discovered[sub_path] = item
                    discovered.update(
                        find_components(item, prefix=sub_path, visited=visited)
                    )

    return discovered
