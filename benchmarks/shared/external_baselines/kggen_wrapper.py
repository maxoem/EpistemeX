#!/usr/bin/env python3
"""Pinned two-stage KGGen-style external KG baseline wrapper (Mo et al., 2025).

Executes the standard KGGen two-stage prompting protocol using any injected
:class:`~episteme_contracts.protocols.models.StructuredLLM` backbone without
importing ``episteme_pipeline``:

1. **Stage 1 (Entity Extraction):** Extract surface entity names from passage.
2. **Stage 2 (Relation Extraction):** Extract ``[subject, predicate, object]``
   relations grounded in the extracted entity list and active schema predicates.

Outputs a per-document JSON bundle (``{doc_id: {"entities": [...], "relations": [...]}}``)
compatible with :func:`episteme_eval.baselines.external.ingest_external_baseline_bundle`
(``format="kggen"``) and
:meth:`episteme_eval.orchestration.benchmark_runner.BenchmarkSystemSpec.from_external_bundle`.

References
----------
.. [1] Mo, B., Yu, K., Kazdan, J., et al. (2025). KGGen: Extracting Knowledge
   Graphs from Plain Text with Language Models. *arXiv:2502.09956*.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.models import StructuredLLM
from episteme_contracts.schema import DEFAULT_SCHEMA, SchemaConfig
from episteme_eval.baselines.base import PromptBundleLike, resolve_prompt_bundle
from episteme_eval.benchmarks.base import BenchmarkBundle
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

KGGEN_WRAPPER_VERSION = "kggen-wrapper-1.0.0"

KGGEN_ENTITY_PROMPT = (
    "Extract a concise, deduplicated list of key entities mentioned in the text.\n"
    "Allowed entity types: {node_types}\n"
    "Text:\n{passage}\n"
)

KGGEN_RELATION_PROMPT = (
    "Given the extracted entities and source text, extract all factual directed "
    "relations as [subject, predicate, object] triples.\n"
    "Use only exact entity names from the extracted list when possible.\n"
    "Allowed relation predicates: {relation_types}\n"
    "Entities: {entities}\n"
    "Text:\n{passage}\n"
)


class KGGenEntityListOutput(BaseModel):
    """Stage-1 KGGen structured output listing extracted entity surface names."""

    entities: list[str] = Field(default_factory=list)


class KGGenRelationListOutput(BaseModel):
    """Stage-2 KGGen structured output listing extracted ``[s, p, o]`` triples."""

    relations: list[list[str]] = Field(default_factory=list)


def _fingerprint_llm(llm: StructuredLLM) -> Any:
    """Return deterministic fingerprint payload for an injected ``StructuredLLM``."""
    if isinstance(llm, Fingerprintable):
        return llm.fingerprint()
    return {"class": type(llm).__name__}


class KGGenBaselineWrapper:
    """Pinned two-stage KGGen-style external KG extractor over ``StructuredLLM``.

    Parameters
    ----------
    llm : StructuredLLM
        Backbone LLM implementing the pure-contract ``StructuredLLM`` protocol.
    schema : SchemaConfig or None, optional
        Schema supplying entity node types and relation predicate vocabularies.
    entity_prompt : str or PromptBundleLike or None, optional
        Stage-1 entity extraction prompt template or bundle. Defaults to
        ``KGGEN_ENTITY_PROMPT``.
    relation_prompt : str or PromptBundleLike or None, optional
        Stage-2 relation extraction prompt template or bundle. Defaults to
        ``KGGEN_RELATION_PROMPT``.
    decoding_strategy : str, default "direct_constrained"
        Constrained decoding strategy forwarded to ``predict_structured``.
    """

    def __init__(
        self,
        llm: StructuredLLM,
        *,
        schema: SchemaConfig | None = None,
        entity_prompt: str | PromptBundleLike | None = None,
        relation_prompt: str | PromptBundleLike | None = None,
        decoding_strategy: str = "direct_constrained",
    ) -> None:
        """Initialize the pinned KGGen external KG baseline wrapper."""
        if not isinstance(llm, StructuredLLM):
            raise TypeError(
                "KGGenBaselineWrapper requires an llm satisfying StructuredLLM."
            )
        self.llm = llm
        self.schema = schema or DEFAULT_SCHEMA
        (
            self._entity_prompt_bundle,
            self.entity_prompt,
            self._entity_prompt_fp,
        ) = resolve_prompt_bundle(entity_prompt, KGGEN_ENTITY_PROMPT)
        (
            self._relation_prompt_bundle,
            self.relation_prompt,
            self._relation_prompt_fp,
        ) = resolve_prompt_bundle(relation_prompt, KGGEN_RELATION_PROMPT)
        self.decoding_strategy = decoding_strategy

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable wrapper configuration."""
        return {
            "class": type(self).__name__,
            "wrapper_version": KGGEN_WRAPPER_VERSION,
            "entity_prompt_fp": self._entity_prompt_fp,
            "relation_prompt_fp": self._relation_prompt_fp,
            "decoding_strategy": self.decoding_strategy,
            "schema_fp": stable_fingerprint(self.schema.model_dump(mode="json")),
            "llm": _fingerprint_llm(self.llm),
        }

    async def extract_document(
        self,
        passage: str,
        *,
        doc_id: str,
    ) -> dict[str, Any]:
        """Run two-stage KGGen extraction on a single document passage.

        Parameters
        ----------
        passage : str
            Plain-text document contents.
        doc_id : str
            Canonical benchmark document identifier.

        Returns
        -------
        dict of str to Any
            KGGen-format payload containing ``doc_id``, ``entities``, and
            ``relations`` (list of ``[subject, predicate, object]`` triples).
        """
        node_types_str = self.schema.node_types_str()
        rel_types_str = self.schema.relation_types_str()

        try:
            raw_ents = await self.llm.predict_structured(
                KGGenEntityListOutput,
                self._entity_prompt_bundle,
                strategy=self.decoding_strategy,
                node_types=node_types_str,
                passage=passage,
            )
            ent_out = (
                raw_ents
                if isinstance(raw_ents, KGGenEntityListOutput)
                else KGGenEntityListOutput.model_validate(raw_ents)
            )
        except (ValidationError, ValueError, TypeError, RuntimeError) as exc:
            logger.warning(
                "KGGenBaselineWrapper entity extraction failed for doc_id=%s: %s",
                doc_id,
                exc,
            )
            return {"doc_id": doc_id, "entities": [], "relations": []}

        entities = list(
            dict.fromkeys(e.strip() for e in ent_out.entities if e and e.strip())
        )
        if not entities:
            return {"doc_id": doc_id, "entities": [], "relations": []}

        try:
            raw_rels = await self.llm.predict_structured(
                KGGenRelationListOutput,
                self._relation_prompt_bundle,
                strategy=self.decoding_strategy,
                relation_types=rel_types_str,
                entities=", ".join(entities),
                passage=passage,
            )
            rel_out = (
                raw_rels
                if isinstance(raw_rels, KGGenRelationListOutput)
                else KGGenRelationListOutput.model_validate(raw_rels)
            )
        except (ValidationError, ValueError, TypeError, RuntimeError) as exc:
            logger.warning(
                "KGGenBaselineWrapper relation extraction failed for doc_id=%s: %s",
                doc_id,
                exc,
            )
            return {"doc_id": doc_id, "entities": entities, "relations": []}

        cleaned_rels: list[list[str]] = []
        for item in rel_out.relations:
            if len(item) >= 3:
                s, p, o = (
                    str(item[0]).strip(),
                    str(item[1]).strip(),
                    str(item[2]).strip(),
                )
                if s and p and o:
                    cleaned_rels.append([s, p, o])

        return {
            "doc_id": doc_id,
            "entities": entities,
            "relations": cleaned_rels,
        }


async def run_kggen_wrapper_on_bundle(
    bundle: BenchmarkBundle,
    llm: StructuredLLM,
    *,
    output_path: str | Path | None = None,
    schema: SchemaConfig | None = None,
    entity_prompt: str | PromptBundleLike | None = None,
    relation_prompt: str | PromptBundleLike | None = None,
    decoding_strategy: str = "direct_constrained",
) -> dict[str, dict[str, Any]]:
    """Run :class:`KGGenBaselineWrapper` across every document in ``bundle``.

    Parameters
    ----------
    bundle : BenchmarkBundle
        Multi-document benchmark split (sliced cleanly per ``doc_id``).
    llm : StructuredLLM
        Backbone LLM implementing ``StructuredLLM``.
    output_path : str or Path or None, optional
        Optional path where the per-document JSON bundle is written.
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to ``bundle.schema_config``.
    entity_prompt : str or PromptBundleLike or None, optional
        Optional Stage-1 entity extraction prompt template or bundle override.
    relation_prompt : str or PromptBundleLike or None, optional
        Optional Stage-2 relation extraction prompt template or bundle override.
    decoding_strategy : str, default "direct_constrained"
        Constrained decoding strategy forwarded to ``predict_structured``.

    Returns
    -------
    dict of str to dict of str to Any
        Per-document KGGen predictions keyed by ``doc_id``.
    """
    wrapper = KGGenBaselineWrapper(
        llm,
        schema=schema or bundle.schema_config,
        entity_prompt=entity_prompt,
        relation_prompt=relation_prompt,
        decoding_strategy=decoding_strategy,
    )
    predictions: dict[str, dict[str, Any]] = {}
    for doc_bundle in bundle.iter_document_bundles():
        doc_id = doc_bundle.document_ids[0]
        passage = "\n\n".join(c.text for c in doc_bundle.chunks if c.text.strip())
        predictions[doc_id] = await wrapper.extract_document(passage, doc_id=doc_id)

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(predictions, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return predictions


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point inspecting wrapper configuration or verifying offline files."""
    parser = argparse.ArgumentParser(
        description=(
            "Pinned KGGen external KG baseline wrapper. Use "
            "run_kggen_wrapper_on_bundle() programmatically with a StructuredLLM "
            "adapter to generate per-document JSON predictions."
        )
    )
    parser.add_argument(
        "--print-fingerprint",
        action="store_true",
        help="Print deterministic prompt/version fingerprint JSON and exit.",
    )
    args = parser.parse_args(argv)
    if args.print_fingerprint:
        info = {
            "wrapper": "kggen",
            "version": KGGEN_WRAPPER_VERSION,
            "entity_prompt_fp": stable_fingerprint(KGGEN_ENTITY_PROMPT),
            "relation_prompt_fp": stable_fingerprint(KGGEN_RELATION_PROMPT),
        }
        print(json.dumps(info, indent=2))
        return 0
    return 0


__all__ = [
    "KGGEN_ENTITY_PROMPT",
    "KGGEN_RELATION_PROMPT",
    "KGGEN_WRAPPER_VERSION",
    "KGGenBaselineWrapper",
    "KGGenEntityListOutput",
    "KGGenRelationListOutput",
    "main",
    "run_kggen_wrapper_on_bundle",
]

if __name__ == "__main__":
    raise SystemExit(main())
