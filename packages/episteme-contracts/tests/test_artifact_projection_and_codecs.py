"""Unit tests for pure artifact payloads, bidirectional codecs, and projection in episteme-contracts."""

from __future__ import annotations

from episteme_contracts.artifact_codecs import (
    ChunkCodec,
    DocumentCodec,
    EpistemicDeficitCodec,
    GlobalRelationCodec,
    LinkedEntityCodec,
    LocalRelationCodec,
    TheoryAtomCodec,
    TheoryRelationCodec,
    TripleCodec,
)
from episteme_contracts.artifact_payloads import (
    CanonicalizationPayload,
    FusionDecisionPayload,
    TheoreticalEnrichmentPayload,
)
from episteme_contracts.artifact_projection import (
    ArtifactStateProjector,
    ReadOnlyArtifactCollection,
)
from episteme_contracts.artifacts import ArtifactEnvelope, ArtifactKind
from episteme_contracts.domain import (
    EntityConception,
    EpistemicDeficit,
    EpistemicDeficitKind,
    L1Chunk,
    L1Document,
    L2Entity,
    L2Triple,
    TextAnchor,
    TheoryAtom,
    TheoryRelation,
)
from episteme_contracts.protocols.query import TheorySubgraphQuery


def _env(
    artifact_id: str,
    kind: ArtifactKind,
    payload: object,
    *,
    identity_key: str | None = None,
) -> ArtifactEnvelope[object]:
    """Construct a minimal artifact envelope for projection tests."""
    return ArtifactEnvelope(
        artifact_id=artifact_id,
        identity_key=identity_key or artifact_id,
        kind=kind,
        run_id="run-1",
        phase_name="test",
        method="unit",
        payload=payload,
    )


def test_bidirectional_codecs_round_trip_losslessly() -> None:
    """Verify all lifted codecs round-trip domain contracts with zero data loss."""
    doc = L1Document(
        id="d1",
        title="Principia",
        source_path="principia.md",
        chapter_count=3,
        chunk_count=10,
    )
    assert DocumentCodec.to_domain(DocumentCodec.to_payload(doc)) == doc

    chunk = L1Chunk(
        id="c1",
        text="Force equals mass times acceleration.",
        source_doc_id="d1",
        sequence_index=0,
        token_count=7,
        text_anchor=TextAnchor(
            source_doc_id="d1",
            table_id="tbl-1",
            table_row=2,
            table_col=3,
        ),
    )
    assert ChunkCodec.to_domain(ChunkCodec.to_payload(chunk)) == chunk

    ent = L2Entity(
        id="e1",
        label="Concept",
        name="Force",
        source_chunk_ids=["c1"],
        conceptions=[
            EntityConception(
                id="con-1",
                entity_id="e1",
                perspective="Newton",
                description="Impressed action",
            )
        ],
    )
    assert LinkedEntityCodec.to_domain(LinkedEntityCodec.to_payload(ent)) == ent

    local_t = L2Triple(
        subject_id="e1",
        predicate="IMPLIES",
        object_id="e2",
        confidence=0.9,
        scope="local",
        source_chunk_id="c1",
    )
    global_t = L2Triple(
        subject_id="e1",
        predicate="SUPPORTS",
        object_id="e2",
        confidence=0.8,
        scope="global",
        source_chunk_id="c1",
    )
    assert (
        LocalRelationCodec.to_domain(LocalRelationCodec.to_payload(local_t)) == local_t
    )
    assert (
        GlobalRelationCodec.to_domain(GlobalRelationCodec.to_payload(global_t))
        == global_t
    )
    assert TripleCodec.to_domain(TripleCodec.to_payload(local_t)) == local_t
    assert TripleCodec.to_domain(TripleCodec.to_payload(global_t)) == global_t

    atom = TheoryAtom(
        id="a1",
        text="F = ma",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c1",
        entity_ids=["e1"],
        modal_prior=0.85,
        text_anchor=TextAnchor(
            source_doc_id="d1",
            table_id="tbl-1",
            table_row=1,
            table_col=0,
        ),
    )
    assert TheoryAtomCodec.to_domain(TheoryAtomCodec.to_payload(atom)) == atom

    rel = TheoryRelation(
        id="r1",
        source_id="a1",
        target_id="a2",
        premise_ids=("a1",),
        relation_type="SUPPORTS_ARG",
        confidence=0.9,
        scope="global",
    )
    assert TheoryRelationCodec.to_domain(TheoryRelationCodec.to_payload(rel)) == rel

    deficit = EpistemicDeficit(
        deficit_id="def-1",
        deficit_kind=EpistemicDeficitKind.ENTHYMEME_GAP,
        severity=0.7,
        target_chunk_ids=["c1"],
    )
    assert (
        EpistemicDeficitCodec.to_domain(EpistemicDeficitCodec.to_payload(deficit))
        == deficit
    )


def test_artifact_state_projector_canonicalizes_l2_l3_and_queries() -> None:
    """Verify pure ArtifactStateProjector handles pi_L2, pi_L3, enrichments, and TheorySubgraphQuery."""
    doc = L1Document(
        id="d1", title="Test", source_path="doc.md", chapter_count=1, chunk_count=1
    )
    chunk = L1Chunk(
        id="c1", text="P1 and P2", source_doc_id="d1", sequence_index=0, token_count=3
    )
    e1 = L2Entity(id="e1", label="Concept", name="Mass", source_chunk_ids=["c1"])
    e2 = L2Entity(
        id="e2", label="Concept", name="Inertial Mass", source_chunk_ids=["c1"]
    )
    canon = CanonicalizationPayload(
        canonical_id="e1", original_artifact_ids=["e1", "e2"]
    )
    t_global = L2Triple(
        subject_id="e2",
        predicate="RELATED_TO",
        object_id="e1",
        confidence=0.9,
        scope="global",
    )

    a_root = TheoryAtom(
        id="a0",
        text="Law 0",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c1",
        entity_ids=["e1"],
    )
    a1 = TheoryAtom(
        id="a1",
        text="Law 1",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c1",
        entity_ids=["e1"],
    )
    a2 = TheoryAtom(
        id="a2",
        text="Law 1 dup",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c1",
        entity_ids=["e1"],
    )
    a3 = TheoryAtom(
        id="a3",
        text="Critique",
        component_type="EmpiricalStatement",
        source_chunk_id="c1",
        entity_ids=["e1"],
    )
    a_supp = TheoryAtom(
        id="a_supp",
        text="What if not Law 1",
        component_type="TheoreticalHypothesis",
        source_chunk_id="c1",
        intensional_mode="suppositional",
    )

    rel_spec = TheoryRelation(
        id="r_spec",
        source_id="a0",
        target_id="a2",
        relation_type="SPECIALIZES",
        confidence=0.9,
        scope="global",
    )
    rel_supp = TheoryRelation(
        id="r_supp",
        source_id="a2",
        target_id="a3",
        relation_type="SUPPORTS_ARG",
        confidence=0.8,
        scope="global",
    )
    rel_atk = TheoryRelation(
        id="r_atk",
        source_id="a_supp",
        target_id="a2",
        relation_type="ATTACKS",
        confidence=0.85,
        scope="global",
    )
    rel_undercut = TheoryRelation(
        id="r_under",
        source_id="a3",
        target_id="r_supp",
        undercuts_relation_id="r_supp",
        relation_type="UNDERCUTS",
        confidence=0.95,
        scope="global",
    )

    fusion = FusionDecisionPayload(
        decision_id="fus-1",
        artifact_ids=["a1", "a2"],
        decision_type="merge",
        canonical_artifact_id="a1",
    )
    enr = TheoreticalEnrichmentPayload(
        enrichment_id="enr-1",
        cluster_id="cluster-c1",
        theory_id="t1",
        claimant_atom_ids=["a1"],
        local_tenability=0.88,
        equilibrium_strengths={"a1": 0.91},
        aggregated_tenability=0.88,
        admissible_blur_delta=0.1,
        is_tenable=True,
    )

    collection = ReadOnlyArtifactCollection(
        [
            _env("doc-1", ArtifactKind.DOCUMENT, DocumentCodec.to_payload(doc)),
            _env("chk-1", ArtifactKind.CHUNK, ChunkCodec.to_payload(chunk)),
            _env("ent-1", ArtifactKind.LINKED_ENTITY, LinkedEntityCodec.to_payload(e1)),
            _env("ent-2", ArtifactKind.LINKED_ENTITY, LinkedEntityCodec.to_payload(e2)),
            _env("can-1", ArtifactKind.CANONICALIZATION, canon),
            _env(
                "glb-1",
                ArtifactKind.GLOBAL_RELATION,
                GlobalRelationCodec.to_payload(t_global),
            ),
            _env("at-0", ArtifactKind.THEORY_ATOM, TheoryAtomCodec.to_payload(a_root)),
            _env("at-1", ArtifactKind.THEORY_ATOM, TheoryAtomCodec.to_payload(a1)),
            _env("at-2", ArtifactKind.THEORY_ATOM, TheoryAtomCodec.to_payload(a2)),
            _env("at-3", ArtifactKind.THEORY_ATOM, TheoryAtomCodec.to_payload(a3)),
            _env("at-s", ArtifactKind.THEORY_ATOM, TheoryAtomCodec.to_payload(a_supp)),
            _env(
                "rl-spec",
                ArtifactKind.THEORY_RELATION,
                TheoryRelationCodec.to_payload(rel_spec),
            ),
            _env(
                "rl-supp",
                ArtifactKind.THEORY_RELATION,
                TheoryRelationCodec.to_payload(rel_supp),
            ),
            _env(
                "rl-atk",
                ArtifactKind.THEORY_RELATION,
                TheoryRelationCodec.to_payload(rel_atk),
            ),
            _env(
                "rl-und",
                ArtifactKind.THEORY_RELATION,
                TheoryRelationCodec.to_payload(rel_undercut),
            ),
            _env("fus-1", ArtifactKind.FUSION_DECISION, fusion),
            _env("enr-1", ArtifactKind.THEORETICAL_ENRICHMENT, enr),
        ]
    )

    state = ArtifactStateProjector.project_full_state(collection)
    assert len(state.entities) == 1
    assert state.entities[0].id == "e1"
    assert state.l2_equivalence_clusters["e1"] == frozenset({"e1", "e2"})
    # Self-loop induced by merging e2 -> e1 on global triple is dropped
    assert state.global_triples == []

    # Canonical L3 merges a2 -> a1 while keeping a_supp distinct
    canon_ids = {a.id for a in state.canonical_theory_atoms}
    assert canon_ids == {"a0", "a1", "a3", "a_supp"}
    a1_canon = next(a for a in state.canonical_theory_atoms if a.id == "a1")
    assert a1_canon.equilibrium_strength == 0.91
    assert state.l3_fusion_clusters["a1"] == frozenset({"a1", "a2"})

    # TheorySubgraphQuery contract
    query = state.to_subgraph_query()
    assert isinstance(query, TheorySubgraphQuery)
    assert [a.id for a in state.poset_ancestors(("a1",))] == ["a0"]
    cone_atoms, _cone_rels, excluded_supp = state.k_hop_cone(
        ("a1",), perspective="author", depth=2
    )
    assert "a_supp" in excluded_supp
    assert all(a.id != "a_supp" for a in cone_atoms)
    contrastive = state.contrastive_anchors(("e1",), perspective="author")
    assert isinstance(contrastive, list)
