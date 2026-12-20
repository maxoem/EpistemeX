#!/usr/bin/env python3
"""Pinned external LLM Argument Mining baseline wrapper (ADU + ARC + L3 undercutters).

Implements a standalone joint prompting baseline following Peldszus & Stede (2015)
and Mayer et al. (2020) schemas using only the pure-contract
:class:`~episteme_contracts.protocols.models.StructuredLLM` protocol (zero
``episteme_pipeline`` imports).

Supports emitting per-document predictions in any of the three Argument Graph
external ingestion formats supported by
:func:`episteme_eval.baselines.external.ingest_external_baseline_bundle`:
- ``arg_jsonl`` (JSONL file with ``components`` and ``relations`` per document)
- ``brat`` (directory of paired ``.txt``/``.ann`` files)
- ``grapat`` (directory of GraPat ``<arggraph>`` ``.xml`` files)

References
----------
.. [1] Peldszus, A., & Stede, M. (2015). Joint Prediction in MST-Style Discourse
   Parsing for Argumentation Mining. *EMNLP*, 938–948.
.. [2] Mayer, T., Cabrio, E., & Villata, S. (2020). Transformer-based Argument
   Mining for Healthcare Applications. *ECAI*, 2108–2115.
"""

from __future__ import annotations

import argparse
import json
import logging
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from episteme_contracts.evaluation import FewShotExemplar
from episteme_contracts.fingerprint import Fingerprintable, stable_fingerprint
from episteme_contracts.protocols.models import StructuredLLM
from episteme_contracts.schema import (
    DEFAULT_SCHEMA,
    IntensionalMode,
    IntensionalModeLiteral,
    SchemaConfig,
)
from episteme_eval.baselines.base import PromptBundleLike, resolve_prompt_bundle
from episteme_eval.benchmarks.base import BenchmarkBundle
from pydantic import BaseModel, Field, ValidationError, field_validator

logger = logging.getLogger(__name__)

ARG_MINING_WRAPPER_VERSION = "external-arg-mining-1.0.0"

EXTERNAL_ARG_MINING_PROMPT = (
    "You are an external argument mining system.\n"
    "Analyze the passage and extract all argumentative discourse units (ADUs) "
    "and directed argument relations strictly using the allowed schema.\n"
    "Allowed component types: {component_types}\n"
    "Allowed argument relation types: {argument_relation_types}\n"
    "For each component include optional intensional_mode ('asserted', "
    "'attributed', 'suppositional', or 'historical') and attributed_to.\n"
    "For each relation include optional id, conjunctive premise_ids for linked "
    "arguments, and undercuts_relation_id for second-order undercutters.\n"
    "{few_shot_block}"
    "Passage:\n{passage}\n"
)


class ExternalArgComponent(BaseModel):
    """Structured ADU component predicted by the external argument mining wrapper."""

    id: str
    text: str
    component_type: str = "Claim"
    char_start: int | None = None
    char_end: int | None = None
    intensional_mode: IntensionalModeLiteral = "asserted"
    attributed_to: str | None = None
    confidence: float = 0.9

    @field_validator("intensional_mode", mode="before")
    @classmethod
    def _normalize_intensional_mode(cls, value: Any) -> IntensionalModeLiteral:
        """Normalize ``intensional_mode`` via the canonical contract enum."""
        return IntensionalMode.normalize_literal(value)


class ExternalArgRelation(BaseModel):
    """Structured argument relation predicted by the external argument mining wrapper."""

    id: str | None = None
    source_id: str = ""
    target_id: str = ""
    relation_type: str = "SUPPORTS_ARG"
    premise_ids: list[str] = Field(default_factory=list)
    undercuts_relation_id: str | None = None
    confidence: float = 0.9


class ExternalArgMiningOutput(BaseModel):
    """Structured output returned by the external LLM argument mining wrapper."""

    components: list[ExternalArgComponent] = Field(default_factory=list)
    relations: list[ExternalArgRelation] = Field(default_factory=list)


def _fingerprint_llm(llm: StructuredLLM) -> Any:
    """Return deterministic fingerprint payload for an injected ``StructuredLLM``."""
    if isinstance(llm, Fingerprintable):
        return llm.fingerprint()
    return {"class": type(llm).__name__}


def _escape_format_braces(text: str) -> str:
    """Escape literal braces so injected task framing survives ``str.format``."""
    return text.replace("{", "{{").replace("}", "}}")


def _format_few_shot_block(
    examples: Sequence[FewShotExemplar | Mapping[str, Any] | str] | None,
) -> str:
    """Render optional dev-split few-shot exemplars for template interpolation.

    Returned text is passed as the ``few_shot_block`` keyword argument to
    ``str.format(**prompt_args)``, so braces are kept unescaped.
    """
    if not examples:
        return ""
    lines = ["Few-Shot Examples:"]
    for idx, ex in enumerate(examples, start=1):
        if isinstance(ex, FewShotExemplar):
            rendered = json.dumps(
                {"input": ex.input_text, "output": ex.expected_output},
                sort_keys=True,
                ensure_ascii=False,
            )
        elif isinstance(ex, str):
            rendered = ex.strip()
        elif isinstance(ex, Mapping):
            rendered = json.dumps(dict(ex), sort_keys=True, ensure_ascii=False)
        else:
            raise TypeError(f"Unsupported few-shot exemplar type: {type(ex).__name__}")
        if rendered:
            lines.append(f"Example {idx}:\n{rendered}")
    if len(lines) == 1:
        return ""
    return "\n\n".join(lines) + "\n\n"


def _safe_filename(doc_id: str) -> str:
    """Convert a benchmark ``doc_id`` into a portable single-segment filename."""
    return doc_id.replace("::", "__").replace("/", "_")


def _locate_span(
    passage: str, quote: str, start: int | None, end: int | None
) -> tuple[int, int]:
    """Resolve character offsets for a predicted ADU span within ``passage``."""
    if start is not None and end is not None and 0 <= start <= end <= len(passage):
        return int(start), int(end)
    idx = passage.find(quote) if quote else -1
    if idx >= 0:
        return idx, idx + len(quote)
    return 0, min(len(quote), len(passage))


def _serialize_brat_pair(doc_id: str, record: Mapping[str, Any]) -> tuple[str, str]:
    """Serialize a normalized argument mining record into BRAT ``(txt, ann)`` strings."""
    passage = str(record.get("text") or "")
    lines: list[str] = []
    t_id_by_comp: dict[str, str] = {}
    attr_counter = 1
    for idx, comp in enumerate(record.get("components") or (), start=1):
        t_id = f"T{idx}"
        t_id_by_comp[str(comp["id"])] = t_id
        c_text = str(comp.get("text") or "")
        start, end = _locate_span(
            passage, c_text, comp.get("char_start"), comp.get("char_end")
        )
        comp_type = str(comp.get("component_type") or "Claim")
        lines.append(f"{t_id}\t{comp_type} {start} {end}\t{c_text}")
        mode = str(comp.get("intensional_mode") or "asserted")
        if mode != "asserted":
            lines.append(f"A{attr_counter}\tIntensionalMode {t_id} {mode}")
            attr_counter += 1
        attributed = comp.get("attributed_to")
        if attributed:
            lines.append(f"A{attr_counter}\tAttributedTo {t_id} {attributed}")
            attr_counter += 1

    r_id_by_rel: dict[str, str] = {}
    for idx, rel in enumerate(record.get("relations") or (), start=1):
        r_id = f"R{idx}"
        if rel.get("id"):
            r_id_by_rel[str(rel["id"])] = r_id

    for idx, rel in enumerate(record.get("relations") or (), start=1):
        r_id = f"R{idx}"
        raw_src = str(rel.get("source_id") or "")
        if not raw_src and rel.get("premise_ids"):
            raw_src = str(rel["premise_ids"][0])
        src_ref = t_id_by_comp.get(raw_src, raw_src)
        und_ref = rel.get("undercuts_relation_id")
        if und_ref:
            tgt_ref = r_id_by_rel.get(str(und_ref), str(und_ref))
        else:
            raw_tgt = str(rel.get("target_id") or "")
            tgt_ref = t_id_by_comp.get(raw_tgt, r_id_by_rel.get(raw_tgt, raw_tgt))
        rel_type = str(rel.get("relation_type") or "SUPPORTS_ARG")
        lines.append(f"{r_id}\t{rel_type} Arg1:{src_ref} Arg2:{tgt_ref}")
    del doc_id
    return passage, "\n".join(lines) + ("\n" if lines else "")


def _serialize_grapat_xml(doc_id: str, record: Mapping[str, Any]) -> str:
    """Serialize a normalized argument mining record into GraPat ``<arggraph>`` XML."""
    root = ET.Element("arggraph", attrib={"id": doc_id})
    edu_id_by_comp: dict[str, str] = {}
    adu_id_by_comp: dict[str, str] = {}
    for idx, comp in enumerate(record.get("components") or (), start=1):
        cid = str(comp["id"])
        edu_id = f"e{idx}"
        adu_id = f"a{idx}"
        edu_id_by_comp[cid] = edu_id
        adu_id_by_comp[cid] = adu_id
        edu_el = ET.SubElement(root, "edu", attrib={"id": edu_id})
        edu_el.text = str(comp.get("text") or "")
        ctype = str(comp.get("component_type") or "").strip().lower()
        mode = str(comp.get("intensional_mode") or "asserted").strip().lower()
        adu_type = "opp" if (ctype == "opponent" or mode == "attributed") else "pro"
        ET.SubElement(root, "adu", attrib={"id": adu_id, "type": adu_type})
        ET.SubElement(
            root,
            "edge",
            attrib={"id": f"s{idx}", "src": edu_id, "trg": adu_id, "type": "seg"},
        )

    rel_id_by_local: dict[str, str] = {}
    for idx, rel in enumerate(record.get("relations") or (), start=1):
        cid = f"c{idx}"
        if rel.get("id"):
            rel_id_by_local[str(rel["id"])] = cid

    extra_counter = 1
    for idx, rel in enumerate(record.get("relations") or (), start=1):
        cid = f"c{idx}"
        premises = [str(p) for p in (rel.get("premise_ids") or ()) if p]
        raw_src = str(rel.get("source_id") or "")
        if not premises and raw_src:
            premises = [raw_src]
        if not premises:
            continue
        primary_src = adu_id_by_comp.get(premises[0], premises[0])
        und_ref = rel.get("undercuts_relation_id")
        rel_type_upper = str(rel.get("relation_type") or "SUPPORTS_ARG").upper()
        if und_ref:
            trg_ref = rel_id_by_local.get(str(und_ref), str(und_ref))
            grapat_type = "und"
        else:
            raw_tgt = str(rel.get("target_id") or "")
            trg_ref = adu_id_by_comp.get(raw_tgt, rel_id_by_local.get(raw_tgt, raw_tgt))
            if "UNDERCUT" in rel_type_upper:
                grapat_type = "und"
            elif "ATTACK" in rel_type_upper or "REBUT" in rel_type_upper:
                grapat_type = "reb"
            else:
                grapat_type = "sup"
        ET.SubElement(
            root,
            "edge",
            attrib={"id": cid, "src": primary_src, "trg": trg_ref, "type": grapat_type},
        )
        for extra_prem in premises[1:]:
            extra_src = adu_id_by_comp.get(extra_prem, extra_prem)
            ET.SubElement(
                root,
                "edge",
                attrib={
                    "id": f"add{extra_counter}",
                    "src": extra_src,
                    "trg": cid,
                    "type": "add",
                },
            )
            extra_counter += 1

    return ET.tostring(root, encoding="unicode")


class _FramedPromptBundle:
    """Lightweight ``PromptBundleLike`` wrapper prepending task framing."""

    def __init__(
        self,
        *,
        direct_template: str,
        base_prompt_fp: Any,
        task_framing: str,
    ) -> None:
        """Initialize the framed prompt bundle."""
        self.direct_template = direct_template
        self._base_prompt_fp = base_prompt_fp
        self._task_framing = task_framing

    def __str__(self) -> str:
        """Return ``direct_template`` so caches and loggers never hash object addresses."""
        return self.direct_template

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint capturing base prompt and task framing."""
        return {
            "class": type(self).__name__,
            "base_prompt_fp": self._base_prompt_fp,
            "task_framing": self._task_framing,
            "direct_template_fp": stable_fingerprint(self.direct_template),
        }


class ExternalLLMArgMiningWrapper:
    """Pinned external LLM Argument Mining baseline wrapper over ``StructuredLLM``.

    Parameters
    ----------
    llm : StructuredLLM
        Backbone LLM implementing ``StructuredLLM``.
    schema : SchemaConfig or None, optional
        Schema supplying argument component and relation vocabularies.
    prompt_template : str or PromptBundleLike or None, optional
        Joint ADU/ARC prompting template or prompt bundle. Defaults to
        ``EXTERNAL_ARG_MINING_PROMPT``.
    task_framing : str or None, optional
        Optional task-framing instructions prepended before the template.
    few_shot_examples : Sequence of FewShotExemplar or Mapping or str or None, optional
        Optional dev-split few-shot exemplars.
    decoding_strategy : str, default "direct_constrained"
        Constrained decoding strategy forwarded to ``predict_structured``.
    """

    def __init__(
        self,
        llm: StructuredLLM,
        *,
        schema: SchemaConfig | None = None,
        prompt_template: str | PromptBundleLike | None = None,
        task_framing: str | None = None,
        few_shot_examples: (
            Sequence[FewShotExemplar | Mapping[str, Any] | str] | None
        ) = None,
        decoding_strategy: str = "direct_constrained",
    ) -> None:
        """Initialize the pinned external LLM argument mining wrapper."""
        if not isinstance(llm, StructuredLLM):
            raise TypeError(
                "ExternalLLMArgMiningWrapper requires an llm satisfying StructuredLLM."
            )
        self.llm = llm
        self.schema = schema or DEFAULT_SCHEMA
        base_bundle, base_template, base_fp = resolve_prompt_bundle(
            prompt_template, EXTERNAL_ARG_MINING_PROMPT
        )
        clean_framing = (
            task_framing.strip()
            if isinstance(task_framing, str) and task_framing.strip()
            else None
        )
        if clean_framing is not None:
            framed_template = (
                f"Task Framing:\n{_escape_format_braces(clean_framing)}\n\n"
                f"{base_template}"
            )
            if isinstance(base_bundle, str):
                self._prompt_bundle: str | PromptBundleLike = framed_template
                self._prompt_fp: Any = stable_fingerprint(
                    {
                        "base_prompt_fp": base_fp,
                        "task_framing": clean_framing,
                        "direct_template_fp": stable_fingerprint(framed_template),
                    }
                )
            else:
                framed_bundle = _FramedPromptBundle(
                    direct_template=framed_template,
                    base_prompt_fp=base_fp,
                    task_framing=clean_framing,
                )
                self._prompt_bundle = framed_bundle
                self._prompt_fp = framed_bundle.fingerprint()
            self.prompt_template = framed_template
        else:
            self._prompt_bundle = base_bundle
            self._prompt_fp = base_fp
            self.prompt_template = base_template
        self._task_framing = clean_framing
        self._few_shot_block = _format_few_shot_block(few_shot_examples)
        self.decoding_strategy = decoding_strategy

    @property
    def prompt_fingerprint(self) -> str:
        """Return deterministic SHA-256 hex digest of the effective prompt config."""
        payload = {
            "prompt_fp": self._prompt_fp,
            "task_framing": self._task_framing,
            "few_shot_fp": stable_fingerprint(self._few_shot_block),
        }
        return stable_fingerprint(payload)

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic JSON-serializable wrapper configuration."""
        return {
            "class": type(self).__name__,
            "wrapper_version": ARG_MINING_WRAPPER_VERSION,
            "prompt_fp": self._prompt_fp,
            "task_framing": self._task_framing,
            "few_shot_fp": stable_fingerprint(self._few_shot_block),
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
        """Extract Argument Graph components and relations for a single document.

        Parameters
        ----------
        passage : str
            Plain-text document contents.
        doc_id : str
            Canonical benchmark document identifier.

        Returns
        -------
        dict of str to Any
            ``arg_jsonl``-compatible record containing ``doc_id``, ``text``,
            ``components``, and ``relations``.
        """
        prompt_args = {
            "component_types": ", ".join(self.schema.component_types),
            "argument_relation_types": ", ".join(self.schema.argument_relation_types),
            "few_shot_block": self._few_shot_block,
            "passage": passage,
        }
        try:
            raw_out = await self.llm.predict_structured(
                ExternalArgMiningOutput,
                self._prompt_bundle,
                strategy=self.decoding_strategy,
                **prompt_args,
            )
            parsed = (
                raw_out
                if isinstance(raw_out, ExternalArgMiningOutput)
                else ExternalArgMiningOutput.model_validate(raw_out)
            )
        except (ValidationError, ValueError, TypeError, RuntimeError) as exc:
            logger.warning(
                "ExternalLLMArgMiningWrapper failed for doc_id=%s: %s", doc_id, exc
            )
            return {
                "doc_id": doc_id,
                "text": passage,
                "components": [],
                "relations": [],
            }

        return {
            "doc_id": doc_id,
            "text": passage,
            "components": [c.model_dump(mode="json") for c in parsed.components],
            "relations": [r.model_dump(mode="json") for r in parsed.relations],
        }


async def run_arg_mining_wrapper_on_bundle(
    bundle: BenchmarkBundle,
    llm: StructuredLLM,
    *,
    output_path: str | Path | None = None,
    output_format: Literal["arg_jsonl", "brat", "grapat"] = "arg_jsonl",
    schema: SchemaConfig | None = None,
    prompt_template: str | PromptBundleLike | None = None,
    task_framing: str | None = None,
    few_shot_examples: Sequence[FewShotExemplar | Mapping[str, Any] | str]
    | None = None,
    decoding_strategy: str = "direct_constrained",
) -> dict[str, dict[str, Any]]:
    """Run :class:`ExternalLLMArgMiningWrapper` across every document in ``bundle``.

    Parameters
    ----------
    bundle : BenchmarkBundle
        Multi-document argument benchmark split (sliced per ``doc_id``).
    llm : StructuredLLM
        Backbone LLM implementing ``StructuredLLM``.
    output_path : str or Path or None, optional
        Optional output JSONL file path (for ``arg_jsonl``) or directory path
        (for ``brat`` / ``grapat``).
    output_format : {"arg_jsonl", "brat", "grapat"}, default "arg_jsonl"
        Serialization format written when ``output_path`` is provided.
    schema : SchemaConfig or None, optional
        Optional schema override; defaults to ``bundle.schema_config``.
    prompt_template : str or PromptBundleLike or None, optional
        Optional custom prompt template or prompt bundle override.
    task_framing : str or None, optional
        Optional task-framing instructions prepended before the template.
    few_shot_examples : Sequence of FewShotExemplar or Mapping or str or None, optional
        Optional dev-split few-shot exemplars.
    decoding_strategy : str, default "direct_constrained"
        Constrained decoding strategy forwarded to ``predict_structured``.

    Returns
    -------
    dict of str to dict of str to Any
        Per-document argument graph predictions keyed by ``doc_id``.
    """
    wrapper = ExternalLLMArgMiningWrapper(
        llm,
        schema=schema or bundle.schema_config,
        prompt_template=prompt_template,
        task_framing=task_framing,
        few_shot_examples=few_shot_examples,
        decoding_strategy=decoding_strategy,
    )
    records: dict[str, dict[str, Any]] = {}
    for doc_bundle in bundle.iter_document_bundles():
        doc_id = doc_bundle.document_ids[0]
        passage = "\n\n".join(c.text for c in doc_bundle.chunks if c.text.strip())
        records[doc_id] = await wrapper.extract_document(passage, doc_id=doc_id)

    if output_path is not None:
        out = Path(output_path)
        if output_format == "arg_jsonl":
            out.parent.mkdir(parents=True, exist_ok=True)
            lines = [json.dumps(rec, ensure_ascii=False) for rec in records.values()]
            out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        elif output_format == "brat":
            out.mkdir(parents=True, exist_ok=True)
            for doc_id, rec in records.items():
                if "::" in doc_id:
                    lang_part, graph_part = doc_id.split("::", 1)
                    target_dir = out / lang_part
                    target_dir.mkdir(parents=True, exist_ok=True)
                    stem = _safe_filename(graph_part)
                    txt_str, ann_str = _serialize_brat_pair(graph_part, rec)
                    (target_dir / f"{stem}.txt").write_text(txt_str, encoding="utf-8")
                    (target_dir / f"{stem}.ann").write_text(ann_str, encoding="utf-8")
                else:
                    stem = _safe_filename(doc_id)
                    txt_str, ann_str = _serialize_brat_pair(doc_id, rec)
                    (out / f"{stem}.txt").write_text(txt_str, encoding="utf-8")
                    (out / f"{stem}.ann").write_text(ann_str, encoding="utf-8")
        elif output_format == "grapat":
            out.mkdir(parents=True, exist_ok=True)
            for doc_id, rec in records.items():
                if "::" in doc_id:
                    lang_part, graph_part = doc_id.split("::", 1)
                    target_dir = out / lang_part
                    target_dir.mkdir(parents=True, exist_ok=True)
                    xml_path = target_dir / f"{_safe_filename(graph_part)}.xml"
                    xml_str = _serialize_grapat_xml(graph_part, rec)
                else:
                    xml_path = out / f"{_safe_filename(doc_id)}.xml"
                    xml_str = _serialize_grapat_xml(doc_id, rec)
                xml_path.write_text(xml_str, encoding="utf-8")
        else:
            raise ValueError(f"Unsupported output_format: {output_format!r}")

    return records


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point printing wrapper provenance metadata."""
    parser = argparse.ArgumentParser(
        description=(
            "Pinned external LLM Argument Mining baseline wrapper. Use "
            "run_arg_mining_wrapper_on_bundle() programmatically with a "
            "StructuredLLM adapter to emit arg_jsonl, BRAT, or GraPat outputs."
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
            "wrapper": "external_arg_mining",
            "version": ARG_MINING_WRAPPER_VERSION,
            "prompt_fp": stable_fingerprint(EXTERNAL_ARG_MINING_PROMPT),
        }
        print(json.dumps(info, indent=2))
        return 0
    return 0


__all__ = [
    "ARG_MINING_WRAPPER_VERSION",
    "EXTERNAL_ARG_MINING_PROMPT",
    "ExternalArgComponent",
    "ExternalArgMiningOutput",
    "ExternalArgRelation",
    "ExternalLLMArgMiningWrapper",
    "main",
    "run_arg_mining_wrapper_on_bundle",
]

if __name__ == "__main__":
    raise SystemExit(main())
