"""Deterministic tests for ISSUE-177 prompt regimes, gleaning injection, and rubrics."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
import yaml
from episteme_contracts.domain import TheoryAtom
from episteme_contracts.protocols.decision import DecisionScore
from episteme_contracts.protocols.models import StructuredLLM
from episteme_contracts.schema import SchemaConfig
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.decision.gleaning import FixedPassGleaningOracle
from episteme_pipeline.llm.cache import DiskCachedStructuredLLM
from episteme_pipeline.phases.phase2_entity_discovery.models import (
    ExtractedEntity,
    NERExtractionOutput,
)
from episteme_pipeline.phases.phase2_entity_discovery.ner_extractor import (
    LLMNERExtractor,
)
from episteme_pipeline.phases.phase4_argument_mining.acc_classifier import (
    LLMACCClassifier,
)
from episteme_pipeline.phases.phase4_argument_mining.classifiers import (
    JevACCClassifier,
    JevARCClassifier,
)
from episteme_pipeline.phases.phase4_argument_mining.models import (
    ACCOutput,
    DomainNeutralACCOutput,
    DomainNeutralExtractedComponent,
)
from episteme_pipeline.prompts import (
    NER_GLEANING_PROMPT,
    DefaultPromptProvider,
    DomainNeutralPromptProvider,
    StructuredPromptBundle,
    prompts_domain_neutral,
)
from episteme_pipeline.prompts.domain_neutral_prompts import (
    DOMAIN_NEUTRAL_PROFILE_NAME,
    DOMAIN_NEUTRAL_PROFILE_VERSION,
)
from episteme_pipeline.runtime.manifest_tracker import ManifestTracker
from episteme_pipeline.runtime.workflow_dag import WorkflowDAG

_ARG_MICROTEXTS_SCHEMA = SchemaConfig(
    version="arg-microtexts-1.0",
    component_types=["Proponent", "Opponent", "Claim"],
    argument_relation_types=["SUPPORTS_ARG", "ATTACKS", "UNDERCUTS"],
    component_definitions={
        "Proponent": "Argumentative discourse unit (ADU) advancing the proponent's stance.",
        "Opponent": "Argumentative discourse unit (ADU) voicing an opponent objection or rebuttal.",
        "Claim": "Central thesis or root ADU of the microtext argument graph.",
    },
    argument_relation_definitions={
        "SUPPORTS_ARG": "Support or example relation (GraPat sup / exa / add).",
        "ATTACKS": "Rebuttal attack targeting an ADU conclusion (GraPat reb).",
        "UNDERCUTS": "Higher-order undercutting defeater targeting an inference edge (GraPat und).",
    },
    relation_polarities={"SUPPORTS_ARG": 1, "ATTACKS": -1, "UNDERCUTS": -1},
    component_partitions={"Proponent": "A", "Opponent": "A", "Claim": "A"},
)

_ABSTRCT_SCHEMA = SchemaConfig(
    version="abstrct-1.0",
    component_types=["MajorClaim", "Claim", "Premise"],
    argument_relation_types=["SUPPORTS_ARG", "ATTACKS"],
    component_definitions={
        "MajorClaim": "Primary overarching biomedical RCT conclusion or thesis.",
        "Claim": "Intermediate clinical claim or efficacy conclusion.",
        "Premise": "Empirical trial observation or clinical evidence supporting/attacking a claim.",
    },
    argument_relation_definitions={
        "SUPPORTS_ARG": "Supportive evidential relation from premise/claim to target claim.",
        "ATTACKS": "Attack or partial-attack counter-evidence relation.",
    },
    relation_polarities={"SUPPORTS_ARG": 1, "ATTACKS": -1},
    component_partitions={"MajorClaim": "A", "Claim": "A", "Premise": "B"},
)


class _RecordingStructuredLLM(StructuredLLM):
    """Deterministic ``StructuredLLM`` double that formats every prompt template."""

    def __init__(self, responses: list[NERExtractionOutput]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def predict_text(
        self,
        prompt: Any,
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> str:
        """Return deterministic empty text output."""
        return ""

    async def predict_structured(
        self,
        output_cls: type[Any],
        prompt_bundle: Any,
        strategy: Any = "direct_constrained",
        fallback_behavior: Any = "retry_then_omit",
        llm_kwargs: dict[str, Any] | None = None,
        **prompt_args: Any,
    ) -> Any:
        """Format the incoming prompt strictly to catch missing ``KeyError`` placeholders."""
        template = (
            prompt_bundle.direct_template
            if isinstance(prompt_bundle, StructuredPromptBundle)
            else str(prompt_bundle)
        )
        rendered = template.format(**prompt_args)
        self.calls.append(
            {
                "output_cls": output_cls,
                "template": template,
                "rendered": rendered,
                "kwargs": dict(prompt_args),
            }
        )
        return self._responses.pop(0)


class _RecordingDecisionEngine:
    """Deterministic ``DecisionEngine`` double recording choice options."""

    def __init__(self, selected_option: str) -> None:
        self.selected_option = selected_option
        self.calls: list[dict[str, Any]] = []

    async def evaluate_choice(
        self,
        state: str,
        question: str,
        options: dict[str, str],
        **kwargs: Any,
    ) -> DecisionScore:
        """Record the received options and return a calibrated choice decision."""
        self.calls.append(
            {"state": state, "question": question, "options": dict(options)}
        )
        return DecisionScore(
            selected_option=self.selected_option,
            class_probability=0.93,
            empirical_accuracy=0.91,
            prediction_set=[self.selected_option],
        )


def _kg_schema() -> SchemaConfig:
    """Return a minimal custom KG schema with explicit definitions."""
    return SchemaConfig(
        version="custom-kg-1.0",
        node_types=["Disease", "Drug", "Gene"],
        relation_types=["TREATS", "ASSOCIATED_WITH"],
        node_definitions={
            "Disease": "A medical condition or disorder.",
            "Drug": "A pharmacological intervention.",
            "Gene": "A hereditary DNA segment.",
        },
        relation_definitions={
            "TREATS": "Indicates the drug treats the disease.",
            "ASSOCIATED_WITH": "Indicates a statistical or biological association.",
        },
    )


@pytest.mark.asyncio
async def test_ner_gleaning_injects_schema_and_formats_default_and_custom_templates(
    tmp_path: Path,
) -> None:
    """Verify gleaning passes inject ``entity_types`` and ``relation_types`` without ``KeyError``."""
    schema = _kg_schema()
    ent = ExtractedEntity(
        id="e1", label="Drug", name="Aspirin", mention_quote="Aspirin"
    )
    llm_default = _RecordingStructuredLLM(
        [
            NERExtractionOutput(entities=[ent], triples=[]),
            NERExtractionOutput(entities=[], triples=[]),
        ]
    )
    extractor_default = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(llm_default, cache_dir=tmp_path / "cache_default"),
        prompts=prompts_domain_neutral().get_bundle("ner_extraction"),
        stopping_oracle=FixedPassGleaningOracle(max_passes=1),
    )
    await extractor_default.extract(
        chunk_id="c1",
        chunk_text="Aspirin treats headache.",
        schema=schema,
    )
    assert len(llm_default.calls) == 2
    glean_call = llm_default.calls[1]
    assert glean_call["kwargs"]["entity_types"] == "Disease, Drug, Gene"
    assert glean_call["kwargs"]["relation_types"] == "TREATS, ASSOCIATED_WITH"
    assert "Disease, Drug, Gene" in glean_call["rendered"]
    assert "TREATS, ASSOCIATED_WITH" in glean_call["rendered"]
    assert "{entity_types}" in NER_GLEANING_PROMPT
    assert "{relation_types}" in NER_GLEANING_PROMPT

    # Custom gleaning template referencing optional definitions
    custom_defs_bundle = StructuredPromptBundle(
        direct_template=(
            "{global_structural_anchor}{working_memory_context}"
            "Types: {entity_types}\nDefs:\n{entity_type_definitions}\n"
            "Rels: {relation_types}\nRelDefs:\n{relation_type_definitions}\n{chunk_text}"
        ),
        gleaning_template=(
            "Text: {chunk_text}\nPrior: {prior_extractions}\n"
            "Types: {entity_types}\nDefs:\n{entity_type_definitions}\n"
            "Rels: {relation_types}\nRelDefs:\n{relation_type_definitions}"
        ),
    )
    llm_defs = _RecordingStructuredLLM(
        [
            NERExtractionOutput(entities=[ent], triples=[]),
            NERExtractionOutput(entities=[], triples=[]),
        ]
    )
    extractor_defs = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(llm_defs, cache_dir=tmp_path / "cache_defs"),
        prompts=custom_defs_bundle,
        stopping_oracle=FixedPassGleaningOracle(max_passes=1),
    )
    await extractor_defs.extract(
        chunk_id="c2",
        chunk_text="Aspirin treats headache.",
        schema=schema,
    )
    assert "Disease: A medical condition or disorder." in llm_defs.calls[0]["rendered"]
    assert (
        "TREATS: Indicates the drug treats the disease."
        in llm_defs.calls[1]["rendered"]
    )

    # Legacy custom gleaning template omitting schema placeholders must also succeed
    legacy_bundle = StructuredPromptBundle(
        direct_template="{global_structural_anchor}{working_memory_context}{entity_types}{relation_types}{chunk_text}",
        gleaning_template="Prior: {prior_extractions}\nChunk: {chunk_text}",
    )
    llm_legacy = _RecordingStructuredLLM(
        [
            NERExtractionOutput(entities=[ent], triples=[]),
            NERExtractionOutput(entities=[], triples=[]),
        ]
    )
    extractor_legacy = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(llm_legacy, cache_dir=tmp_path / "cache_legacy"),
        prompts=legacy_bundle,
        stopping_oracle=FixedPassGleaningOracle(max_passes=1),
    )
    await extractor_legacy.extract(
        chunk_id="c3",
        chunk_text="Aspirin treats headache.",
        schema=schema,
    )
    assert (
        llm_legacy.calls[1]["rendered"]
        == "Prior: Aspirin\nChunk: Aspirin treats headache."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("schema", "expected_label", "expected_keys"),
    [
        (_ARG_MICROTEXTS_SCHEMA, "Proponent", ("Proponent", "Opponent", "Claim")),
        (_ABSTRCT_SCHEMA, "MajorClaim", ("MajorClaim", "Claim", "Premise")),
    ],
)
@pytest.mark.parametrize("bundle_mode", ["none", "default", "domain_neutral"])
async def test_jev_acc_classifier_derives_criteria_from_schema_definitions(
    schema: SchemaConfig,
    expected_label: str,
    expected_keys: tuple[str, ...],
    bundle_mode: str,
) -> None:
    """Verify ``JevACCClassifier`` derives choice rubrics from ``schema.component_definitions``."""
    prompts: StructuredPromptBundle | None
    if bundle_mode == "none":
        prompts = None
    elif bundle_mode == "default":
        prompts = DefaultPromptProvider().get_bundle("acc_classification")
    else:
        prompts = prompts_domain_neutral().get_bundle("acc_classification")

    engine = _RecordingDecisionEngine(selected_option=expected_label)
    classifier = JevACCClassifier(decision_engine=engine, prompts=prompts)
    atoms, rels = await classifier.classify(
        chunk_id="chunk_0",
        tagged_text="<AC1>Clinical evidence indicates reduced mortality.</AC1>",
        adu_ids=["AC1"],
        schema=schema,
    )
    assert rels == []
    assert len(atoms) == 1
    assert atoms[0].component_type == expected_label
    assert len(engine.calls) == 1
    received_options = engine.calls[0]["options"]
    assert tuple(received_options.keys()) == expected_keys
    for key in expected_keys:
        assert received_options[key] == schema.component_definitions[key]


@pytest.mark.asyncio
async def test_jev_acc_and_arc_respect_custom_criteria_and_empty_definition_fallbacks() -> (
    None
):
    """Verify explicit custom criteria override schema definitions and missing defs fall back cleanly."""
    custom_acc_bundle = StructuredPromptBundle(
        direct_template="ignored",
        decision_template="Classify unit:",
        decision_criteria={"Proponent": "CUSTOM PROPONENT RUBRIC"},
    )
    engine_acc = _RecordingDecisionEngine(selected_option="Proponent")
    acc = JevACCClassifier(decision_engine=engine_acc, prompts=custom_acc_bundle)
    await acc.classify(
        chunk_id="c1",
        tagged_text="<AC1>We should fund public transit.</AC1>",
        adu_ids=["AC1"],
        schema=_ARG_MICROTEXTS_SCHEMA,
    )
    assert engine_acc.calls[0]["options"]["Proponent"] == "CUSTOM PROPONENT RUBRIC"
    assert (
        engine_acc.calls[0]["options"]["Opponent"]
        == _ARG_MICROTEXTS_SCHEMA.component_definitions["Opponent"]
    )

    sparse_schema = SchemaConfig(
        version="sparse-1.0",
        component_types=["CustomUnit", "Claim"],
        component_definitions={},
        argument_relation_types=["CUSTOM_SUPPORT", "CUSTOM_UNKNOWN"],
        argument_relation_definitions={},
        relation_polarities={
            "CUSTOM_SUPPORT": 1,
            "SUPPORTS_ARG": 1,
            "CUSTOM_UNKNOWN": 0,
        },
    )
    engine_sparse = _RecordingDecisionEngine(selected_option="CustomUnit")
    acc_sparse = JevACCClassifier(decision_engine=engine_sparse)
    await acc_sparse.classify(
        chunk_id="c2",
        tagged_text="<AC1>Unit text.</AC1>",
        adu_ids=["AC1"],
        schema=sparse_schema,
    )
    assert (
        engine_sparse.calls[0]["options"]["CustomUnit"]
        == "Argumentative component of type CustomUnit"
    )
    assert "central proposition" in engine_sparse.calls[0]["options"]["Claim"].lower()

    engine_arc = _RecordingDecisionEngine(selected_option="SUPPORTS_ARG")
    arc = JevARCClassifier(
        decision_engine=engine_arc,
        prompts=prompts_domain_neutral().get_bundle("arc_classification"),
    )
    arc_options = arc._build_choice_options(_ARG_MICROTEXTS_SCHEMA)
    assert (
        arc_options["SUPPORTS_ARG"]
        == _ARG_MICROTEXTS_SCHEMA.argument_relation_definitions["SUPPORTS_ARG"]
    )
    assert (
        arc_options["UNDERCUTS"]
        == _ARG_MICROTEXTS_SCHEMA.argument_relation_definitions["UNDERCUTS"]
    )
    assert "NEUTRAL" in arc_options

    sparse_arc_options = arc._build_choice_options(sparse_schema)
    assert (
        sparse_arc_options["CUSTOM_UNKNOWN"] == "Argumentative relation CUSTOM_UNKNOWN"
    )
    assert "evidence" in sparse_arc_options["CUSTOM_SUPPORT"].lower()


def test_domain_neutral_profile_has_no_philosophy_bias_and_matches_yaml() -> None:
    """Verify ``prompts_domain_neutral`` omits philosophy/German fields and matches YAML verbatim."""
    provider = prompts_domain_neutral()
    assert isinstance(provider, DomainNeutralPromptProvider)

    forbidden_substrings = (
        "history of philosophy",
        "formal logic",
        "philosophy of science",
        "sneed",
        "stegmüller",
        "balzer",
        "synthetisch",
        "analytisch",
        "essentieller allsatz",
        "lokalisierter allsatz",
        "existenzsatz",
    )
    for name in sorted(provider._bundles):
        bundle = provider.get_bundle(name)
        texts = [
            bundle.direct_template,
            bundle.reasoning_template or "",
            bundle.format_template or "",
            bundle.gleaning_template or "",
            bundle.decision_template or "",
        ]
        if isinstance(bundle.decision_criteria, dict):
            texts.extend(bundle.decision_criteria.values())
        joined_lower = "\n".join(texts).lower()
        for forbidden in forbidden_substrings:
            assert forbidden not in joined_lower, (
                f"Found domain-biased token {forbidden!r} in bundle {name!r}"
            )

    assert provider.get_bundle("acc_classification").decision_criteria is None
    assert provider.get_bundle("arc_classification").decision_criteria is None

    cfg = provider.populate_config(PipelineConfig())
    assert cfg.phase1.enable_epistemic_relevance_gating is False
    assert cfg.phase1.relevance_gating_scope == "disabled"
    assert cfg.phase1.epistemic_relevance_prompts is not None
    assert cfg.phase4.include_schurz_epistemic_fields is False

    # Verify canonical YAML artifact parity
    repo_root = Path(__file__).resolve().parents[3]
    yaml_path = repo_root / "benchmarks" / "shared" / "prompts_domain_neutral.yaml"
    assert yaml_path.exists()
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert data["profile_name"] == DOMAIN_NEUTRAL_PROFILE_NAME
    assert data["version"] == DOMAIN_NEUTRAL_PROFILE_VERSION
    assert data["prompt_regime"] == "zero_tuning_schema_only"
    assert data["bundle_fingerprint"] == provider.bundle_fingerprint()
    assert data["defaults"]["enable_epistemic_relevance_gating"] is False
    assert data["defaults"]["relevance_gating_scope"] == "disabled"
    assert data["defaults"]["include_schurz_epistemic_fields"] is False
    assert set(data["bundles"].keys()) == set(provider._bundles.keys())
    for name, entry in data["bundles"].items():
        bundle = provider.get_bundle(name)
        assert entry["direct_template"] == bundle.direct_template
        assert entry.get("reasoning_template") == bundle.reasoning_template
        assert entry.get("format_template") == bundle.format_template
        assert entry.get("gleaning_template") == bundle.gleaning_template
        assert entry.get("decision_template") == bundle.decision_template
        assert entry.get("decision_criteria") == bundle.decision_criteria


def test_manifest_tracker_populates_identical_prompt_fingerprints_across_schemas(
    tmp_path: Path,
) -> None:
    """Verify ``ManifestTracker.build_manifest`` records identical prompt SHA-256 hashes across schemas."""
    doc = tmp_path / "sample.txt"
    doc.write_text("Aspirin reduces fever.", encoding="utf-8")

    from episteme_contracts.protocols.phase import PipelineInput

    cfg_a = prompts_domain_neutral().populate_config(
        PipelineConfig(graph_schema=_ARG_MICROTEXTS_SCHEMA)
    )
    cfg_b = prompts_domain_neutral().populate_config(
        PipelineConfig(graph_schema=_ABSTRCT_SCHEMA)
    )

    from unittest.mock import MagicMock

    tracker_a = ManifestTracker(
        config=cfg_a,
        workflow=WorkflowDAG([]),
        manifest_store=MagicMock(),
        artifact_store=MagicMock(),
        post_forward_stages=[],
        decision_engine=None,
        extensions={},
    )
    tracker_b = ManifestTracker(
        config=cfg_b,
        workflow=WorkflowDAG([]),
        manifest_store=MagicMock(),
        artifact_store=MagicMock(),
        post_forward_stages=[],
        decision_engine=None,
        extensions={},
    )
    pipe_input = PipelineInput(source_paths=[str(doc)])
    manifest_a = tracker_a.build_manifest(run_id="run-a", pipeline_input=pipe_input)
    manifest_b = tracker_b.build_manifest(run_id="run-b", pipeline_input=pipe_input)

    assert manifest_a.prompts_fingerprints
    assert manifest_a.prompts_fingerprints == manifest_b.prompts_fingerprints
    assert all(len(fp) == 64 for fp in manifest_a.prompts_fingerprints.values())
    assert manifest_a.schema_fingerprint != manifest_b.schema_fingerprint


@pytest.mark.asyncio
async def test_jev_arc_classifier_custom_criteria_override() -> None:
    """Verify custom ARC criteria override schema definitions when explicitly provided."""
    custom_arc_bundle = StructuredPromptBundle(
        direct_template="ignored",
        decision_template="Classify relation:",
        decision_criteria={
            "SUPPORTS_ARG": "CUSTOM SUPPORT CRITERIA",
            "NEUTRAL": "CUSTOM NEUTRAL CRITERIA",
        },
    )
    engine = _RecordingDecisionEngine(selected_option="SUPPORTS_ARG")
    arc = JevARCClassifier(
        decision_engine=engine,
        prompts=custom_arc_bundle,
        confidence_threshold=0.5,
    )
    atom_a = TheoryAtom(
        id="a1", text="Premise", component_type="Claim", source_chunk_id="c1"
    )
    atom_b = TheoryAtom(
        id="a2", text="Conclusion", component_type="Claim", source_chunk_id="c2"
    )
    rels = await arc.classify_global(
        local_components=[atom_a, atom_b],
        local_relations=[],
        graph_store=AsyncMock(),
        global_extractor=AsyncMock(),
        schema=_ARG_MICROTEXTS_SCHEMA,
    )
    assert len(rels) == 1
    assert engine.calls[0]["options"]["SUPPORTS_ARG"] == "CUSTOM SUPPORT CRITERIA"
    assert engine.calls[0]["options"]["NEUTRAL"] == "CUSTOM NEUTRAL CRITERIA"
    assert (
        engine.calls[0]["options"]["ATTACKS"]
        == _ARG_MICROTEXTS_SCHEMA.argument_relation_definitions["ATTACKS"]
    )


@pytest.mark.asyncio
async def test_llm_acc_classifier_omits_schurz_fields_by_default(
    tmp_path: Path,
) -> None:
    """Verify ``include_schurz_epistemic_fields=False`` removes German Schurz JSON schema fields."""
    neutral_output = DomainNeutralACCOutput(
        components=[
            DomainNeutralExtractedComponent(
                id="AC1",
                component_type="Claim",
                text="Aspirin reduces pain.",
                confidence=0.9,
            )
        ],
        relations=[],
    )
    llm_neutral = _RecordingStructuredLLM([neutral_output])  # type: ignore[list-item]
    acc_neutral = LLMACCClassifier(
        llm=DiskCachedStructuredLLM(llm_neutral, cache_dir=tmp_path / "cache_neutral"),
        prompts=prompts_domain_neutral().get_bundle("acc_classification"),
        include_schurz_epistemic_fields=False,
    )
    atoms, rels = await acc_neutral.classify(
        chunk_id="c1",
        tagged_text="<AC1>Aspirin reduces pain.</AC1>",
        adu_ids=["AC1"],
        schema=_ABSTRCT_SCHEMA,
    )
    assert rels == []
    assert len(atoms) == 1
    assert atoms[0].epistemic_status is None
    assert atoms[0].scope_type is None
    assert llm_neutral.calls[0]["output_cls"] is DomainNeutralACCOutput

    neutral_schema_text = str(DomainNeutralACCOutput.model_json_schema())
    assert "epistemic_status" not in neutral_schema_text
    assert "scope_type" not in neutral_schema_text
    assert "Synthetisch" not in neutral_schema_text
    assert "Analytisch" not in neutral_schema_text

    llm_schurz = _RecordingStructuredLLM([ACCOutput(components=[], relations=[])])  # type: ignore[list-item]
    acc_schurz = LLMACCClassifier(
        llm=DiskCachedStructuredLLM(llm_schurz, cache_dir=tmp_path / "cache_schurz"),
        prompts=DefaultPromptProvider().get_bundle("acc_classification"),
        include_schurz_epistemic_fields=True,
    )
    await acc_schurz.classify(
        chunk_id="c2",
        tagged_text="<AC1>All bachelors are unmarried.</AC1>",
        adu_ids=["AC1"],
        schema=_ABSTRCT_SCHEMA,
    )
    assert llm_schurz.calls[0]["output_cls"] is ACCOutput
    assert acc_neutral.fingerprint() != acc_schurz.fingerprint()
    assert acc_neutral.fingerprint()["include_schurz_epistemic_fields"] is False
    assert acc_schurz.fingerprint()["include_schurz_epistemic_fields"] is True


@pytest.mark.asyncio
async def test_ner_extractor_injects_definitions_referenced_only_in_reasoning_template(
    tmp_path: Path,
) -> None:
    """Verify definition placeholders in ``reasoning_template`` trigger injection."""
    schema = _kg_schema()
    bundle = StructuredPromptBundle(
        direct_template="{global_structural_anchor}{working_memory_context}{entity_types}{relation_types}{chunk_text}",
        reasoning_template=(
            "Analyze with defs:\n{entity_type_definitions}\n{relation_type_definitions}\n{chunk_text}"
        ),
        gleaning_template="Prior: {prior_extractions}\nChunk: {chunk_text}",
    )
    llm = _RecordingStructuredLLM([NERExtractionOutput(entities=[], triples=[])])
    extractor = LLMNERExtractor(
        llm=DiskCachedStructuredLLM(llm, cache_dir=tmp_path / "cache_cot"),
        prompts=bundle,
        stopping_oracle=FixedPassGleaningOracle(max_passes=0),
    )
    await extractor.extract(
        chunk_id="c_cot",
        chunk_text="Aspirin treats headache.",
        schema=schema,
    )
    assert len(llm.calls) == 1
    kwargs = llm.calls[0]["kwargs"]
    assert (
        "Disease: A medical condition or disorder." in kwargs["entity_type_definitions"]
    )
    assert (
        "TREATS: Indicates the drug treats the disease."
        in kwargs["relation_type_definitions"]
    )


def test_jev_arc_classifier_fingerprint_tracks_custom_criteria() -> None:
    """Verify ``JevARCClassifier.fingerprint()`` changes when custom criteria change."""
    engine = _RecordingDecisionEngine(selected_option="SUPPORTS_ARG")
    bundle_a = StructuredPromptBundle(
        direct_template="ignored",
        decision_template="Classify relation:",
        decision_criteria={"SUPPORTS_ARG": "RUBRIC A"},
    )
    bundle_b = StructuredPromptBundle(
        direct_template="ignored",
        decision_template="Classify relation:",
        decision_criteria={"SUPPORTS_ARG": "RUBRIC B"},
    )
    arc_a = JevARCClassifier(decision_engine=engine, prompts=bundle_a)
    arc_b = JevARCClassifier(decision_engine=engine, prompts=bundle_b)
    assert arc_a.fingerprint() != arc_b.fingerprint()
    assert arc_a.fingerprint()["criteria"] == {"SUPPORTS_ARG": "RUBRIC A"}
    assert arc_b.fingerprint()["criteria"] == {"SUPPORTS_ARG": "RUBRIC B"}


def test_yaml_bundle_prompt_provider_defaults_and_tamper_detection(
    tmp_path: Path,
) -> None:
    """Verify YamlBundlePromptProvider propagates defaults and catches fingerprint drift."""
    from episteme_pipeline.prompts.providers import YamlBundlePromptProvider

    repo_root = Path(__file__).resolve().parents[3]
    yaml_path = repo_root / "benchmarks" / "shared" / "prompts_domain_neutral.yaml"
    provider = YamlBundlePromptProvider(yaml_path)
    assert provider.profile_name == "prompts_domain_neutral"
    assert provider.prompt_regime == "zero_tuning_schema_only"
    assert "acc_classification" in provider.bundle_names()
    assert (
        provider.bundle_fingerprint() == prompts_domain_neutral().bundle_fingerprint()
    )
    assert provider.fingerprint()["bundle_fingerprint"] == provider.bundle_fingerprint()

    # Defaults must propagate into PipelineConfig (matching DomainNeutralPromptProvider)
    cfg = PipelineConfig()
    cfg.phase1.enable_epistemic_relevance_gating = True
    cfg.phase1.relevance_gating_scope = "all_chunks"
    cfg.phase4.include_schurz_epistemic_fields = True
    populated = provider.populate_config(cfg)
    assert populated.phase1.enable_epistemic_relevance_gating is False
    assert populated.phase1.relevance_gating_scope == "disabled"
    assert populated.phase1.epistemic_relevance_prompts is not None
    assert populated.phase4.include_schurz_epistemic_fields is False

    # Tampering with any template while preserving declared bundle_fingerprint raises ValueError
    raw_data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    tampered = dict(raw_data)
    tampered_bundles = {k: dict(v) for k, v in raw_data["bundles"].items()}
    tampered_bundles["acc_classification"]["reasoning_template"] = "TAMPERED"
    tampered["bundles"] = tampered_bundles
    tampered_path = tmp_path / "tampered.yaml"
    tampered_path.write_text(yaml.safe_dump(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="bundle_fingerprint"):
        YamlBundlePromptProvider(tampered_path)

    # Without declared bundle_fingerprint, live hash reflects gleaning/criteria/defaults
    base_data = {
        "profile_name": "custom_profile",
        "version": "1.0.0",
        "defaults": {"include_schurz_epistemic_fields": False},
        "bundles": {
            "ner_extraction": {
                "direct_template": "Extract {chunk_text}",
                "gleaning_template": "Glean A",
                "decision_criteria": {"A": "crit A"},
            }
        },
    }
    p1 = tmp_path / "p1.yaml"
    p1.write_text(yaml.safe_dump(base_data), encoding="utf-8")
    fp1 = YamlBundlePromptProvider(p1).bundle_fingerprint()

    changed_glean = yaml.safe_load(p1.read_text(encoding="utf-8"))
    changed_glean["bundles"]["ner_extraction"]["gleaning_template"] = "Glean B"
    p2 = tmp_path / "p2.yaml"
    p2.write_text(yaml.safe_dump(changed_glean), encoding="utf-8")
    assert YamlBundlePromptProvider(p2).bundle_fingerprint() != fp1

    changed_crit = yaml.safe_load(p1.read_text(encoding="utf-8"))
    changed_crit["bundles"]["ner_extraction"]["decision_criteria"] = {"A": "crit B"}
    p3 = tmp_path / "p3.yaml"
    p3.write_text(yaml.safe_dump(changed_crit), encoding="utf-8")
    assert YamlBundlePromptProvider(p3).bundle_fingerprint() != fp1

    changed_defaults = yaml.safe_load(p1.read_text(encoding="utf-8"))
    changed_defaults["defaults"]["include_schurz_epistemic_fields"] = True
    p4 = tmp_path / "p4.yaml"
    p4.write_text(yaml.safe_dump(changed_defaults), encoding="utf-8")
    assert YamlBundlePromptProvider(p4).bundle_fingerprint() != fp1

    bad_path = tmp_path / "bad.yaml"
    bad_path.write_text("- not-a-mapping\n", encoding="utf-8")
    with pytest.raises(TypeError, match="Expected YAML mapping"):
        YamlBundlePromptProvider(bad_path)
