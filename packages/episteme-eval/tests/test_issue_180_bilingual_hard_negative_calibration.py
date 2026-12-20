"""Offline deterministic tests for ISSUE-180 bilingual hard-negative calibration."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from episteme_eval.alignment import (
    DEFAULT_CALIBRATION_FIXTURE_VERSION,
    HARD_NEGATIVE_KINDS,
    OptimalBipartiteTripleAligner,
    ThresholdCalibrationResult,
    calibrate_aligner_thresholds,
    compute_hard_negative_fpr,
    load_calibration_fixture,
)
from episteme_eval.alignment.scoring import (
    compute_pairwise_text_cosine_map,
    parse_verbalized_triple,
    score_standalone_edge_components,
    token_jaccard,
    tokenize,
)

FORBIDDEN_BENCHMARK_TOPICS: frozenset[str] = frozenset(
    {
        "scierc",
        "re-docred",
        "redocred",
        "text2kgbench",
        "abstrct",
        "arg-microtexts",
        "arg_microtexts",
        "microtexts",
        "stnb",
        "physics",
        "philosophy",
        "computer_science",
        "machine_learning",
        "oncology",
        "biomedicine_trials",
        "astronomy",
    }
)


class _BilingualTopicStubEmbedder:
    """Offline deterministic multilingual embedding stub for calibration testing."""

    model_name = "bilingual-topic-stub-v2"

    _TOPIC_KEYWORDS: tuple[tuple[str, ...], ...] = (
        (
            "rna",
            "dna",
            "polymerase",
            "splice",
            "spleiß",
            "intron",
            "protease",
            "capsid",
            "kapsid",
            "ribosom",
            "histon",
            "chromatin",
            "pyruvat",
            "mitochondri",
            "nukleär",
            "nuclear",
            "polypeptid",
            "acetyl",
            "transkript",
            "transcript",
            "zellulär",
            "cellular",
            "viral",
        ),
        (
            "bank",
            "leitzins",
            "policy rate",
            "bond",
            "anleihe",
            "yield",
            "rendite",
            "inflation",
            "fiscal",
            "fiskal",
            "credit",
            "kredit",
            "sovereign",
            "staat",
            "quantitative",
            "konjunktur",
            "schuld",
            "preis",
            "nachfrage",
            "demand",
            "wechselkurs",
            "lohn",
            "wage",
            "kapital",
        ),
        (
            "alluvial",
            "glacial",
            "glazial",
            "gletscher",
            "moraine",
            "moränen",
            "karst",
            "limestone",
            "kalkstein",
            "river",
            "fluss",
            "permafrost",
            "thermokarst",
            "coastal",
            "küste",
            "nehrung",
            "barrier",
            "basalt",
            "lava",
            "sand",
            "dune",
            "dünen",
            "tal ",
            "valley",
        ),
        (
            "judicial",
            "richter",
            "legislative",
            "parlament",
            "due process",
            "rechtsstaat",
            "gehör",
            "supremacy",
            "vorrang",
            "preemption",
            "prior restraint",
            "zensur",
            "presse",
            "press",
            "verfassung",
            "constitutional",
            "federal",
            "bundesrecht",
            "föderal",
            "exekutiv",
            "executive",
            "scrutiny",
            "verhältnismäßigkeit",
            "seerecht",
            "maritime",
        ),
    )

    _POLARITY_POSITIVE: tuple[str, ...] = ("supports", "implies")
    _POLARITY_NEGATIVE: tuple[str, ...] = ("refutes", "contradicts")

    def _vec(self, text: str) -> list[float]:
        """Build deterministic 68-dim topic + bag-of-tokens + polarity vector."""
        low = text.lower()
        # Separate topic subspace (scaled down for pure relation keywords so
        # SUPPORTS vs REFUTES remain distinguishable).
        vec = [0.0] * 4
        for idx, keywords in enumerate(self._TOPIC_KEYWORDS):
            if any(kw in low for kw in keywords):
                vec[idx] = 0.35
        # 64-dim deterministic hashed bag-of-tokens (character-safe for DE umlauts)
        hash_dims = [0.0] * 64
        for tok in tokenize(text):
            digest = sum((i + 1) * ord(ch) for i, ch in enumerate(tok))
            hash_dims[digest % 64] += 1.0
        # Keep relation polarity partially correlated (shared relation subspace
        # plus opposing polarity component so SUPPORTS vs REFUTES have realistic
        # non-zero cosine similarity instead of being artificially orthogonal).
        pol_dims = [0.0, 0.0, 0.0]
        has_pos = any(p in low for p in self._POLARITY_POSITIVE)
        has_neg = any(p in low for p in self._POLARITY_NEGATIVE)
        if has_pos or has_neg:
            pol_dims[0] = 0.85
        if has_pos:
            pol_dims[1] = 0.85
        if has_neg:
            pol_dims[2] = 0.85
        return [*vec, *hash_dims, *pol_dims]

    async def aget_text_embedding(self, text: str) -> list[float]:
        """Embed a single text string deterministically."""
        return self._vec(text)

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        """Batch-embed text strings deterministically."""
        return [self._vec(t) for t in texts]


def _score_edge_pairs(
    edge_pairs: list[dict[str, Any]],
    vec_map: dict[str, list[float]] | None = None,
) -> list[float]:
    """Score edge pairs using the exact standalone edge similarity function."""
    has_embeddings = bool(vec_map)
    parsed = [
        (
            str(p["a"]),
            str(p["b"]),
            parse_verbalized_triple(str(p["a"])),
            parse_verbalized_triple(str(p["b"])),
        )
        for p in edge_pairs
    ]
    all_texts: list[str] = []
    if has_embeddings:
        seen: set[str] = set()
        for va, vb, (pa, ra, ta), (pb, rb, tb) in parsed:
            for item in (va, vb, pa, ra, ta, pb, rb, tb):
                if item and item not in seen:
                    seen.add(item)
                    all_texts.append(item)
    cos_map = (
        compute_pairwise_text_cosine_map(all_texts, all_texts, vec_map or {})
        if has_embeddings
        else {}
    )

    def _comp(txt_a: str, txt_b: str) -> float:
        lex = token_jaccard(txt_a, txt_b)
        if has_embeddings:
            return max(lex, cos_map.get((txt_a, txt_b), 0.0))
        return lex

    scores: list[float] = []
    for va, vb, (pa, ra, ta), (pb, rb, tb) in parsed:
        prem_sim = _comp(pa, pb)
        tgt_sim = _comp(ta, tb)
        rel_sim = 1.0 if ra == rb and ra else _comp(ra, rb)
        verbal_sim = _comp(va, vb)
        scores.append(
            score_standalone_edge_components(prem_sim, tgt_sim, rel_sim, verbal_sim)
        )
    return scores


def test_german_unicode_tokens_are_preserved() -> None:
    """Verify German umlauts and eszett remain intact during tokenization."""
    assert "verhältnismäßigkeit" in tokenize("Strenge Verhältnismäßigkeit Prüfung")
    assert "spleißosom" in tokenize("Spleißosom Komplex Aufbau")
    assert "äolische" in tokenize("äolische Sand Dünen Wanderung")


def test_paraphrase_calibration_v2_schema_disjointness_and_coverage() -> None:
    """Validate v2 fixture counts, EN/DE balance, disjointness, and negative kinds."""
    fixture = load_calibration_fixture(fixture_version="v2")
    assert fixture["version"] == "v2"

    topics = {str(t).strip().lower() for t in fixture["topics"]}
    assert topics
    assert topics.isdisjoint(FORBIDDEN_BENCHMARK_TOPICS)
    desc_low = str(fixture["description"]).lower()
    for benchmark in (
        "scierc",
        "re-docred",
        "text2kgbench",
        "abstrct",
        "arg-microtexts",
        "stnb",
    ):
        assert benchmark in desc_low

    node_pairs = list(fixture["node_pairs"])
    edge_pairs = list(fixture["edge_pairs"])
    all_pairs = [*node_pairs, *edge_pairs]
    assert 120 <= len(all_pairs) <= 200

    en_pairs = [p for p in all_pairs if p.get("language") == "en"]
    de_pairs = [p for p in all_pairs if p.get("language") == "de"]
    assert len(en_pairs) >= 60
    assert len(de_pairs) >= 60
    assert len(en_pairs) + len(de_pairs) == len(all_pairs)

    for pair in all_pairs:
        assert pair["topic"].strip().lower() in topics
        assert pair["language"] in {"en", "de"}
        assert pair["label"] in {0, 1}
        assert "negative_kind" in pair
        if pair["label"] == 1:
            assert pair["negative_kind"] is None
        else:
            assert pair["negative_kind"] in HARD_NEGATIVE_KINDS

    node_pos_jaccards = [
        token_jaccard(str(p["a"]), str(p["b"]))
        for p in node_pairs
        if int(p["label"]) == 1
    ]
    exact_bag_frac = sum(j == 1.0 for j in node_pos_jaccards) / float(
        len(node_pos_jaccards)
    )
    assert exact_bag_frac == 0.0

    expected_kinds = set(HARD_NEGATIVE_KINDS)
    for lang in ("en", "de"):
        edge_neg_kinds = {
            p["negative_kind"]
            for p in edge_pairs
            if p["language"] == lang and p["label"] == 0
        }
        assert edge_neg_kinds == expected_kinds


def test_compute_hard_negative_fpr_and_validation() -> None:
    """Verify per-negative-kind FPR computation and input length validation."""
    fpr = compute_hard_negative_fpr(
        [1, 0, 0, 0, 0],
        [0.9, 0.8, 0.4, 0.75, 0.71],
        [
            None,
            "direction_inversion",
            "direction_inversion",
            "polarity_flip",
            "polarity_flip",
        ],
        threshold=0.72,
    )
    assert fpr == {
        "direction_inversion": 0.5,
        "polarity_flip": 0.5,
    }
    with pytest.raises(ValueError, match="identical lengths"):
        compute_hard_negative_fpr([1, 0], [0.5], [None, "polarity_flip"], 0.5)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "de", "all"])
async def test_calibrate_aligner_thresholds_v2_language_slices(language: str) -> None:
    """Verify language-stratified v2 calibration exposes provenance and FPR fields."""
    node_cal, edge_cal = await calibrate_aligner_thresholds(
        language=language,  # type: ignore[arg-type]
        fixture_version="v2",
    )
    assert isinstance(node_cal, ThresholdCalibrationResult)
    assert isinstance(edge_cal, ThresholdCalibrationResult)
    assert node_cal.fixture_version == "v2"
    assert edge_cal.fixture_version == "v2"
    assert node_cal.language == language
    assert edge_cal.language == language
    assert node_cal.roc_auc >= 0.90
    assert edge_cal.roc_auc >= 0.90
    assert node_cal.youden_j >= 0.80
    assert edge_cal.youden_j >= 0.80
    assert set(edge_cal.hard_negative_fpr) == set(HARD_NEGATIVE_KINDS)
    assert node_cal.hard_negative_fpr


@pytest.mark.asyncio
async def test_calibrate_aligner_thresholds_error_handling() -> None:
    """Verify invalid fixture version, language, or missing language slice raise ValueError."""
    with pytest.raises(ValueError, match="Unsupported fixture_version"):
        load_calibration_fixture(fixture_version="v99")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Unsupported language"):
        await calibrate_aligner_thresholds(language="fr")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="no node/edge pairs"):
        await calibrate_aligner_thresholds(language="de", fixture_version="v1")


@pytest.mark.asyncio
async def test_v2_thresholds_cut_hard_negative_fpr_vs_v1_lexical() -> None:
    """Verify v2 lexical thresholds sharply reduce direction/polarity FPR vs v1."""
    fixture_v2 = load_calibration_fixture(fixture_version="v2")
    edge_pairs = list(fixture_v2["edge_pairs"])
    labels = [int(p["label"]) for p in edge_pairs]
    kinds = [p.get("negative_kind") for p in edge_pairs]
    scores = _score_edge_pairs(edge_pairs)

    _, edge_v1 = await calibrate_aligner_thresholds(fixture_version="v1")
    _, edge_v2 = await calibrate_aligner_thresholds(fixture_version="v2")

    assert edge_v2.threshold > edge_v1.threshold
    fpr_v1 = compute_hard_negative_fpr(labels, scores, kinds, edge_v1.threshold)
    fpr_v2 = compute_hard_negative_fpr(labels, scores, kinds, edge_v2.threshold)

    assert fpr_v1["direction_inversion"] >= 0.80
    assert fpr_v1["polarity_flip"] >= 0.80
    assert fpr_v2["direction_inversion"] < fpr_v1["direction_inversion"] - 0.50
    assert fpr_v2["polarity_flip"] < fpr_v1["polarity_flip"] - 0.50
    assert fpr_v2 == edge_v2.hard_negative_fpr

    pos_scores = [s for lbl, s in zip(labels, scores, strict=True) if lbl == 1]
    recall_v2 = sum(s >= edge_v2.threshold for s in pos_scores) / float(len(pos_scores))
    assert recall_v2 >= 0.85


@pytest.mark.asyncio
async def test_v2_thresholds_cut_hard_negative_fpr_vs_v1_with_embeddings() -> None:
    """Verify v2 thresholds reduce direction/polarity FPR under an offline embedding stub."""
    embedder = _BilingualTopicStubEmbedder()
    fixture_v2 = load_calibration_fixture(fixture_version="v2")
    edge_pairs = list(fixture_v2["edge_pairs"])
    labels = [int(p["label"]) for p in edge_pairs]
    kinds = [p.get("negative_kind") for p in edge_pairs]

    texts: list[str] = []
    seen: set[str] = set()
    for p in edge_pairs:
        va, vb = str(p["a"]), str(p["b"])
        pa, ra, ta = parse_verbalized_triple(va)
        pb, rb, tb = parse_verbalized_triple(vb)
        for item in (va, vb, pa, ra, ta, pb, rb, tb):
            if item and item not in seen:
                seen.add(item)
                texts.append(item)
    vecs = await embedder.aget_text_embedding_batch(texts)
    vec_map = {txt: list(vec) for txt, vec in zip(texts, vecs, strict=True)}
    scores = _score_edge_pairs(edge_pairs, vec_map)

    _, edge_v1 = await calibrate_aligner_thresholds(
        embedding_model=embedder, fixture_version="v1"
    )
    _, edge_v2 = await calibrate_aligner_thresholds(
        embedding_model=embedder, fixture_version="v2"
    )

    assert edge_v2.threshold > edge_v1.threshold
    fpr_v1 = compute_hard_negative_fpr(labels, scores, kinds, edge_v1.threshold)
    fpr_v2 = compute_hard_negative_fpr(labels, scores, kinds, edge_v2.threshold)

    assert fpr_v2["direction_inversion"] < fpr_v1["direction_inversion"] - 0.50
    assert fpr_v2["polarity_flip"] < fpr_v1["polarity_flip"] - 0.50

    pos_scores = [s for lbl, s in zip(labels, scores, strict=True) if lbl == 1]
    recall_v2 = sum(s >= edge_v2.threshold for s in pos_scores) / float(len(pos_scores))
    assert recall_v2 >= 0.85


@pytest.mark.asyncio
async def test_triple_aligner_logs_and_fingerprints_v2_calibration(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify uncalibrated aligners stay tagged uncalibrated and calibrated ones log v2."""
    default_aligner = OptimalBipartiteTripleAligner()
    assert default_aligner.calibration_version == "uncalibrated"
    assert default_aligner.calibration_language is None
    assert default_aligner.fingerprint()["calibration_version"] == "uncalibrated"
    assert default_aligner.fingerprint()["calibration_language"] is None

    with caplog.at_level(logging.INFO, logger="episteme_eval.alignment.triple_aligner"):
        (
            aligner_cal,
            node_cal,
            edge_cal,
        ) = await OptimalBipartiteTripleAligner.calibrated(language="de")

    assert node_cal.fixture_version == DEFAULT_CALIBRATION_FIXTURE_VERSION
    assert edge_cal.fixture_version == DEFAULT_CALIBRATION_FIXTURE_VERSION
    assert node_cal.language == "de"
    assert edge_cal.language == "de"
    assert aligner_cal.calibration_version == "v2"
    assert aligner_cal.calibration_language == "de"
    assert aligner_cal.fingerprint()["calibration_version"] == "v2"
    assert aligner_cal.fingerprint()["calibration_language"] == "de"
    assert any(
        "fixture_version=v2" in rec.getMessage() and "language=de" in rec.getMessage()
        for rec in caplog.records
    )
