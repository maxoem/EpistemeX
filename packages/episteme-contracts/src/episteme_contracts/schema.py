from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from episteme_contracts.fingerprint import stable_fingerprint


class StructuralRelationType(StrEnum):
    """Schema-owned property-graph structural edge type constants.

    These edges represent provenance, containment, structural alignment,
    community membership, and hyperedge reification plumbing rather than
    domain semantic predicates injected into extraction prompts.
    """

    CONTAINS = "CONTAINS"
    EXTRACTED_FROM = "EXTRACTED_FROM"
    SAME_AS = "SAME_AS"
    MENTIONS = "MENTIONS"
    HAS_PREMISE = "HAS_PREMISE"
    CONCLUDES = "CONCLUDES"
    IN_COMMUNITY = "IN_COMMUNITY"


STRUCTURAL_EDGE_TYPES: frozenset[str] = frozenset(StructuralRelationType)

POLARITY_OVERRIDE_TOKENS: dict[str, int] = {
    "+": 1,
    "+1": 1,
    "1": 1,
    "POS": 1,
    "POSITIVE": 1,
    "SUPPORT": 1,
    "-": -1,
    "-1": -1,
    "NEG": -1,
    "NEGATIVE": -1,
    "ATTACK": -1,
    "0": 0,
    "NEUTRAL": 0,
}

L2_NODE_DEFINITIONS: dict[str, str] = {
    "Concept": "Abstract idea, category, mental construct, or theoretical term (e.g. 'Justified True Belief', 'Working Memory').",
    "Person": "Individual thinker, scientist, philosopher, author, or historical figure (e.g. 'Edmund Gettier', 'Immanuel Kant').",
    "Work": "Publication, paper, treatise, book, or essay (e.g. 'Is Justified True Belief Knowledge?', 'Critique of Pure Reason').",
    "Theory": "Cohesive conceptual framework, formal model, doctrine, or system (e.g. 'Classical Theory of Knowledge', 'Behaviorism').",
    "Institution": "Academic school, university, research group, movement, or organization (e.g. 'Vienna Circle', 'Harvard University').",
}

L2_NODE_TYPES: list[str] = list(L2_NODE_DEFINITIONS.keys())

L2_RELATION_DEFINITIONS: dict[str, str] = {
    "RELATED_TO": "General associative semantic connection between entities.",
    "INSTANCE_OF": "Entity is a concrete realization or token of a conceptual type.",
    "PART_OF": "Mereological containment or constituent sub-component.",
    "SUBCLASS_OF": "Taxonomic specialization or categorical subsumption.",
    "SUPPORTS": "Entity evidence or premise positively contributes to another.",
    "REFUTES": "Entity evidence or counterargument denies or falsifies another.",
    "IMPLIES": "Logical, causal, or inferential entailment from source to target.",
    "CONTRADICTS": "Direct propositional inconsistency or mutual exclusivity.",
}

L2_RELATION_TYPES: list[str] = list(L2_RELATION_DEFINITIONS.keys())

L3_COMPONENT_DEFINITIONS: dict[str, str] = {
    "ObservationUnit": "Singular or localized statements containing exclusively observational terms. Act as raw data nodes.",
    "EmpiricalStatement": "Statements containing only logical and empirical concepts.",
    "TheoreticalHypothesis": "Statements containing theoretical concepts or whose quantifiers have theoretical scope. These represent core laws or abstract hypotheses.",
    "CoreExpansion": "Special auxiliary laws and constraints that form a shifting superstructure around the stable theory core.",
}

L3_COMPONENT_TYPES: list[str] = list(L3_COMPONENT_DEFINITIONS.keys())

L3_RELATION_DEFINITIONS: dict[str, str] = {
    "ATTACKS": "Argument component attacks another (critical relationship).",
    "SUPPORTS_ARG": "Argument component provides support for another.",
    "UNDERCUTS": "Argument component undermines the inference of another.",
    "BACKS": "Argument component provides warrant backing for an inference step.",
    "SPECIALIZES": "Directed vertical edges forming a hierarchy where a specialized node inherits and restricts properties from its parent.",
    "CONSTRAINS": "Lateral/horizontal edges crossing overlapping applications to ensure intrinsic properties remain constant.",
    "REDUCES_TO": "Intertheoretical links connecting entirely separate theories, including strict reduction from older to newer theories.",
    "ENTAILS": "Intertheoretical links connecting entirely separate theories, including strict reduction from older to newer theories.",
    "DEDUCES": "Logical entailments between nodes such as Explanation Patterns (Erklärungsschema) and Falsification Patterns (Falsifikationsschema).",
    "COHERES_WITH": "Positive (excitatory) connections between hypotheses that explain evidence, or co-hypotheses that jointly explain a fact.",
    "INHIBITS": "Negative (inhibitory) weights representing incoherence between logically contradictory or competing hypotheses.",
}

L3_RELATION_TYPES: list[str] = list(L3_RELATION_DEFINITIONS.keys())

RELATION_POLARITIES: dict[str, int] = {
    "RELATED_TO": 0,
    "INSTANCE_OF": 0,
    "PART_OF": 0,
    "SUBCLASS_OF": 0,
    "SUPPORTS": 1,
    "REFUTES": -1,
    "IMPLIES": 1,
    "CONTRADICTS": -1,
    "ATTACKS": -1,
    "SUPPORTS_ARG": 1,
    "UNDERCUTS": -1,
    "BACKS": 1,
    "SPECIALIZES": 0,
    "CONSTRAINS": 0,
    "REDUCES_TO": 1,
    "ENTAILS": 1,
    "DEDUCES": 1,
    "COHERES_WITH": 1,
    "INHIBITS": -1,
}


PartitionId = Literal["A", "B"]

COMPONENT_PARTITIONS: dict[str, PartitionId] = {
    "ObservationUnit": "B",
    "EmpiricalStatement": "B",
    "TheoreticalHypothesis": "A",
    "CoreExpansion": "A",
}

SYMMETRIC_RELATIONS: frozenset[str] = frozenset(
    {"RELATED_TO", "CONTRADICTS", "COHERES_WITH"}
)

INVERSE_RELATIONS: dict[str, str] = {
    "PART_OF": "HAS_PART",
    "HAS_PART": "PART_OF",
}

FUNCTIONAL_RELATIONS: frozenset[str] = frozenset()

# Explicit aliases for external argument-mining schemas and custom extensions.
COMPONENT_PARTITION_ALIASES: dict[str, PartitionId] = {
    "Claim": "A",
    "MajorClaim": "A",
    "Premise": "A",
    "TheoreticalClaim": "A",
    "Hypothesis": "A",
    "Principle": "A",
    "Axiom": "A",
    "Law": "A",
    "Theorem": "A",
    "Observation": "B",
    "EmpiricalEvidence": "B",
    "Datum": "B",
}


class ScopeType(str, Enum):
    """Structuralist scope type taxonomy grounded in Schurz (2014).

    Classifies theoretical propositions by logical and empirical quantifier scope.
    """

    ESSENTIELLER_ALLSATZ = "Essentieller Allsatz"
    LOKALISIERTER_ALLSATZ = "Lokalisierter Allsatz"
    LOKALISIERTER_EXISTENZSATZ = "Lokalisierter Existenzsatz"
    STATISTISCHER_ALLSATZ = "Statistischer/probabilistischer Allsatz"
    EXISTENZSATZ = "Existenzsatz"

    @classmethod
    def from_str(cls, val: str | ScopeType | None) -> ScopeType | None:
        """Parse or normalize a string or existing ScopeType into a canonical ScopeType.

        Parameters
        ----------
        val : str or ScopeType or None
            Raw or candidate scope type string.

        Returns
        -------
        ScopeType or None
            Canonical ScopeType enum member, or None if unparseable/empty.
        """
        if val is None:
            return None
        if isinstance(val, cls):
            return val
        s = str(val).strip()
        if not s:
            return None
        for member in cls:
            if s.lower() == member.value.lower() or s.lower() == member.name.lower():
                return member
        norm = s.upper().replace(" ", "_").replace("-", "_").replace("/", "_")
        if "ESSENTIELL" in norm and "ALLSATZ" in norm:
            return cls.ESSENTIELLER_ALLSATZ
        if "LOKALISIERT" in norm and "ALLSATZ" in norm:
            return cls.LOKALISIERTER_ALLSATZ
        if "LOKALISIERT" in norm and "EXISTENZSATZ" in norm:
            return cls.LOKALISIERTER_EXISTENZSATZ
        if "STATISTISCH" in norm or "PROBABILISTISCH" in norm:
            return cls.STATISTISCHER_ALLSATZ
        if "EXISTENZSATZ" in norm:
            return cls.EXISTENZSATZ
        return None


class EpistemicStatus(str, Enum):
    """Structuralist epistemic status taxonomy grounded in Schurz (2014).

    Distinguishes analytic / nomological necessity from empirical / synthetic contingency.
    """

    ANALYTISCH = "Analytisch"
    SYNTHETISCH = "Synthetisch"

    @classmethod
    def from_str(cls, val: str | EpistemicStatus | None) -> EpistemicStatus | None:
        """Parse or normalize a string or existing EpistemicStatus into a canonical EpistemicStatus.

        Parameters
        ----------
        val : str or EpistemicStatus or None
            Raw or candidate epistemic status string.

        Returns
        -------
        EpistemicStatus or None
            Canonical EpistemicStatus enum member, or None if unparseable/empty.
        """
        if val is None:
            return None
        if isinstance(val, cls):
            return val
        s = str(val).strip()
        if not s:
            return None
        for member in cls:
            if s.lower() == member.value.lower() or s.lower() == member.name.lower():
                return member
        norm = s.upper().replace(" ", "_").replace("-", "_")
        if "ANALYT" in norm:
            return cls.ANALYTISCH
        if "SYNTHET" in norm:
            return cls.SYNTHETISCH
        return None


IntensionalModeLiteral = Literal[
    "asserted", "attributed", "suppositional", "historical"
]


class IntensionalMode(str, Enum):
    """Intensional and perspectival scoping mode for propositions (Layer 3).

    Distinguishes genuine authorial assertions from exegetical attributions,
    counterfactual/*Reductio* suppositions, and historical background contexts
    to prevent epistemic scope pollution in D-QBAF evaluation.
    """

    ASSERTED = "asserted"
    ATTRIBUTED = "attributed"
    SUPPOSITIONAL = "suppositional"
    HISTORICAL = "historical"

    @classmethod
    def from_str(cls, val: object) -> IntensionalMode:
        """Parse or normalize an intensional mode label into a canonical member.

        Parameters
        ----------
        val : object
            Raw or candidate intensional mode value.

        Returns
        -------
        IntensionalMode
            Normalized mode member, defaulting to ``IntensionalMode.ASSERTED``.
        """
        if val is None:
            return cls.ASSERTED
        if isinstance(val, cls):
            return val
        s = str(val).strip().lower().replace("-", "_").replace(" ", "_")
        if not s:
            return cls.ASSERTED
        for member in cls:
            if s == member.value or s == member.name.lower():
                return member
        if any(
            k in s
            for k in ("suppos", "reductio", "counterfactual", "hypothesized", "assum")
        ):
            return cls.SUPPOSITIONAL
        if any(
            k in s
            for k in ("attrib", "exeget", "opponent", "report", "cited", "interlocutor")
        ):
            return cls.ATTRIBUTED
        if any(k in s for k in ("histor", "archiv", "background", "chronolog")):
            return cls.HISTORICAL
        if any(k in s for k in ("assert", "author")):
            return cls.ASSERTED
        return cls.ASSERTED

    @classmethod
    def normalize_literal(cls, val: object) -> IntensionalModeLiteral:
        """Normalize any candidate value into a canonical ``IntensionalModeLiteral``.

        Parameters
        ----------
        val : object
            Raw or candidate intensional mode value.

        Returns
        -------
        IntensionalModeLiteral
            Canonical string literal corresponding to the normalized
            :class:`IntensionalMode` member.
        """
        return cast(IntensionalModeLiteral, cls.from_str(val).value)


SCOPE_TYPES: list[str] = [m.value for m in ScopeType]

EPISTEMIC_STATUSES: list[str] = [m.value for m in EpistemicStatus]

INTENSIONAL_MODES: list[str] = [m.value for m in IntensionalMode]


class PredicateAliasSpec(BaseModel):
    """Typed specification mapping an open-vocabulary predicate to schema rules.

    Parameters
    ----------
    canonical : str or None, optional
        Canonical schema relation target (e.g. ``'ATTACKS'`` or ``'SUPPORTS'``).
    polarity : Literal[-1, 0, 1]
        Argumentative polarity: ``+1`` (support), ``0`` (neutral), or ``-1`` (attack).
    definition : str, default ''
        Prompt guidance or semantic description for this predicate alias.
    """

    canonical: str | None = None
    polarity: Literal[-1, 0, 1]
    definition: str = ""


DiagnosticSeverity = Literal["error", "warning", "info"]
SchemaConstraintScope = Literal[
    "node", "relation", "component", "arg_relation", "global"
]


class DomainRangeConstraint(BaseModel):
    """Declarative source and target class constraint for a schema relation.

    Parameters
    ----------
    source_types : list of str, default []
        Allowed source node or component types. Empty means unconstrained.
    target_types : list of str, default []
        Allowed target node or component types. Empty means unconstrained.
    """

    source_types: list[str] = Field(default_factory=list)
    target_types: list[str] = Field(default_factory=list)


class SchemaConstraintPolicy(BaseModel):
    """Typed policy toggle governing enforcement of a built-in formal axiom.

    Parameters
    ----------
    rule_id : str
        Canonical validation rule identifier (e.g. ``'direct_disjointness'``).
    scope : {'node', 'relation', 'component', 'arg_relation', 'global'}, default 'global'
        Ontology scope governed by the policy.
    severity : {'error', 'warning', 'info'}, default 'error'
        Severity level emitted when the rule is violated.
    enabled : bool, default True
        Whether the rule is actively evaluated.
    """

    rule_id: str
    scope: SchemaConstraintScope = "global"
    severity: DiagnosticSeverity = "error"
    enabled: bool = True


class SchemaDiagnostic(BaseModel):
    """Structured TBox well-formedness diagnostic returned by ``validate_schema``.

    Parameters
    ----------
    code : str
        Machine-readable diagnostic code (e.g. ``'MISSING_DEFINITION'``).
    severity : {'error', 'warning', 'info'}
        Severity level of the TBox diagnostic.
    item_type : {'node', 'relation', 'component', 'arg_relation', 'alias', 'global'}
        Ontology element category associated with the diagnostic.
    item_id : str
        Identifier of the offending schema element, or ``'schema'`` for global checks.
    message : str
        Human-readable explanation of the TBox issue.
    """

    code: str
    severity: DiagnosticSeverity
    item_type: Literal[
        "node", "relation", "component", "arg_relation", "alias", "global"
    ]
    item_id: str
    message: str


DEFAULT_VALIDATION_POLICIES: tuple[SchemaConstraintPolicy, ...] = (
    SchemaConstraintPolicy(
        rule_id="direct_disjointness",
        scope="arg_relation",
        severity="error",
        enabled=True,
    ),
    SchemaConstraintPolicy(
        rule_id="transitive_disjointness",
        scope="arg_relation",
        severity="warning",
        enabled=True,
    ),
    SchemaConstraintPolicy(
        rule_id="type_constraints",
        scope="component",
        severity="error",
        enabled=True,
    ),
    SchemaConstraintPolicy(
        rule_id="functional_cardinality",
        scope="relation",
        severity="error",
        enabled=True,
    ),
    SchemaConstraintPolicy(
        rule_id="inverse_symmetry",
        scope="relation",
        severity="warning",
        enabled=True,
    ),
    SchemaConstraintPolicy(
        rule_id="domain_range_conformance",
        scope="relation",
        severity="error",
        enabled=True,
    ),
)


class SchemaConfig(BaseModel):
    """
    Decoupled schema configuration — all node/edge types the pipeline uses.

    Pass a custom instance to PipelineConfig to override the defaults for a
    different domain. Prompt templates receive these lists as {entity_types}
    and {relation_types} at runtime.
    """

    version: str = "v1"
    node_types: list[str] = Field(default_factory=lambda: list(L2_NODE_TYPES))
    relation_types: list[str] = Field(default_factory=lambda: list(L2_RELATION_TYPES))
    node_definitions: dict[str, str] = Field(
        default_factory=lambda: dict(L2_NODE_DEFINITIONS)
    )
    relation_definitions: dict[str, str] = Field(
        default_factory=lambda: dict(L2_RELATION_DEFINITIONS)
    )
    component_types: list[str] = Field(default_factory=lambda: list(L3_COMPONENT_TYPES))
    argument_relation_types: list[str] = Field(
        default_factory=lambda: list(L3_RELATION_TYPES)
    )
    component_definitions: dict[str, str] = Field(
        default_factory=lambda: dict(L3_COMPONENT_DEFINITIONS)
    )
    argument_relation_definitions: dict[str, str] = Field(
        default_factory=lambda: dict(L3_RELATION_DEFINITIONS)
    )
    relation_polarities: dict[str, int] = Field(
        default_factory=lambda: dict(RELATION_POLARITIES)
    )
    component_partitions: dict[str, PartitionId] = Field(
        default_factory=lambda: dict(COMPONENT_PARTITIONS)
    )
    component_partition_aliases: dict[str, PartitionId] = Field(
        default_factory=lambda: dict(COMPONENT_PARTITION_ALIASES)
    )
    scope_types: list[str] = Field(default_factory=lambda: list(SCOPE_TYPES))
    epistemic_statuses: list[str] = Field(
        default_factory=lambda: list(EPISTEMIC_STATUSES)
    )
    symmetric_relations: frozenset[str] = Field(
        default_factory=lambda: frozenset(SYMMETRIC_RELATIONS)
    )
    inverse_relations: dict[str, str] = Field(
        default_factory=lambda: dict(INVERSE_RELATIONS)
    )
    functional_relations: frozenset[str] = Field(
        default_factory=lambda: frozenset(FUNCTIONAL_RELATIONS)
    )
    predicate_aliases: dict[str, PredicateAliasSpec] = Field(default_factory=dict)
    domain_range_constraints: dict[str, DomainRangeConstraint] = Field(
        default_factory=dict
    )
    disjoint_relations: list[tuple[str, str]] = Field(default_factory=list)
    validation_policies: list[SchemaConstraintPolicy] = Field(
        default_factory=lambda: [p.model_copy() for p in DEFAULT_VALIDATION_POLICIES]
    )

    @field_serializer("symmetric_relations", "functional_relations", when_used="json")
    def _serialize_relation_set(self, value: frozenset[str]) -> list[str]:
        """Serialize relation sets deterministically in sorted order for JSON fingerprints."""
        return sorted(value)

    def node_types_str(self) -> str:
        return ", ".join(self.node_types)

    def relation_types_str(self) -> str:
        return ", ".join(self.relation_types)

    def component_types_str(self) -> str:
        import json

        payload = {
            k: self.component_definitions.get(k, "No description provided.")
            for k in self.component_types
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def argument_relation_types_str(self) -> str:
        import json

        payload = {
            k: self.argument_relation_definitions.get(k, "No description provided.")
            for k in self.argument_relation_types
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def get_relations_with_polarity(self, polarity: int | None = None) -> list[str]:
        """Return relation names filtered by epistemic polarity.

        Parameters
        ----------
        polarity : int or None, default None
            +1 for positive (support/entailment), -1 for negative (attack/undercut),
            0 for neutral/structural. If None, returns all non-zero dialectical relations (+1 and -1).

        Returns
        -------
        list of str
            Relation type names matching the requested polarity.
        """
        if polarity is None:
            return [r for r, p in self.relation_polarities.items() if p != 0]
        return [r for r, p in self.relation_polarities.items() if p == polarity]

    def get_support_relations(self) -> list[str]:
        """Return all relation names with positive support polarity (+1).

        Returns
        -------
        list of str
            Relation types with polarity +1.
        """
        return self.get_relations_with_polarity(1)

    def get_attack_relations(self) -> list[str]:
        """Return all relation names with negative attack polarity (-1).

        Returns
        -------
        list of str
            Relation types with polarity -1.
        """
        return self.get_relations_with_polarity(-1)

    def is_support_relation(self, relation_type: str) -> bool:
        """Check whether a relation type has positive support polarity (+1).

        Parameters
        ----------
        relation_type : str
            Relation type to evaluate.

        Returns
        -------
        bool
            True if relation has polarity +1.
        """
        return (
            self.relation_polarities.get(
                relation_type, self.relation_polarities.get(relation_type.upper(), 0)
            )
            > 0
        )

    def is_attack_relation(self, relation_type: str) -> bool:
        """Check whether a relation type has negative attack polarity (-1).

        Parameters
        ----------
        relation_type : str
            Relation type to evaluate.

        Returns
        -------
        bool
            True if relation has polarity -1.
        """
        return (
            self.relation_polarities.get(
                relation_type, self.relation_polarities.get(relation_type.upper(), 0)
            )
            < 0
        )

    def is_dialectical_relation(self, relation_type: str) -> bool:
        """Check whether a relation type has non-zero dialectical polarity (+1 or -1).

        Parameters
        ----------
        relation_type : str
            Relation type to evaluate.

        Returns
        -------
        bool
            True if relation has non-zero polarity.
        """
        return self.get_relation_polarity(relation_type) != 0

    def get_relation_polarity(self, relation_type: str) -> int:
        """Resolve signed epistemic polarity (``+1``, ``-1``, or ``0``) for a relation.

        Parameters
        ----------
        relation_type : str
            Relation or triple predicate label.

        Returns
        -------
        int
            ``+1`` for support, ``-1`` for attack, or ``0`` for neutral/unknown.
        """
        if not relation_type:
            return 0
        if relation_type in self.relation_polarities:
            return self.relation_polarities[relation_type]
        return self.relation_polarities.get(relation_type.upper(), 0)

    def resolve_edge_polarity(
        self,
        relation_type: str,
        *,
        weight_support: float | None = None,
        weight_attack: float | None = None,
        weight: float | None = None,
    ) -> int:
        """Resolve signed polarity of an edge from directional weights and schema polarity.

        Parameters
        ----------
        relation_type : str
            Relation label.
        weight_support : float or None, optional
            Positive support weight on the edge.
        weight_attack : float or None, optional
            Negative attack weight on the edge.
        weight : float or None, optional
            Signed or magnitude weight fallback.

        Returns
        -------
        int
            ``+1`` for support, ``-1`` for attack, or ``0`` when neutral.
        """
        has_support = weight_support is not None and weight_support > 0.0
        has_attack = weight_attack is not None and weight_attack > 0.0
        if has_support and not has_attack:
            return 1
        if has_attack and not has_support:
            return -1

        schema_pol = self.get_relation_polarity(relation_type)
        if schema_pol != 0:
            return schema_pol

        if weight is not None:
            if weight > 0.0:
                return 1
            if weight < 0.0:
                return -1
        return 0

    def resolve_component_partition(
        self,
        component_type: str,
        *,
        atom_type: str | None = None,
    ) -> PartitionId | None:
        """Resolve epistemic partition (``"A"`` theoretical or ``"B"`` empirical).

        Resolves strictly via canonical ``component_partitions``, declared
        ``component_partition_aliases`` (case-insensitive), and optional
        ``atom_type`` (``"law"`` -> ``"A"``, ``"fact"`` -> ``"B"``).

        Parameters
        ----------
        component_type : str
            Component type label on an atom or extracted argument unit.
        atom_type : str or None, optional
            Logical form role (e.g., ``"law"`` or ``"fact"``).

        Returns
        -------
        {"A", "B"} or None
            Resolved partition identifier, or ``None`` if unknown.
        """
        if component_type:
            direct = self.component_partitions.get(component_type)
            if direct is not None:
                return direct
            lowered = component_type.strip().lower()
            for table in (self.component_partitions, self.component_partition_aliases):
                for key, part in table.items():
                    if key.lower() == lowered:
                        return part
        if atom_type == "law":
            return "A"
        if atom_type == "fact":
            return "B"
        return None

    def get_partition_components(self, partition: PartitionId) -> list[str]:
        """Return canonical schema component types assigned to a partition.

        Parameters
        ----------
        partition : {"A", "B"}
            Target Schurz/Lakatos epistemic partition.

        Returns
        -------
        list of str
            Ordered list of configured ``component_types`` belonging to ``partition``.
        """
        return [
            comp
            for comp in self.component_types
            if self.component_partitions.get(comp) == partition
        ]

    def default_observation_component_type(self) -> str:
        """Return the primary empirical observation component type from this schema.

        Returns
        -------
        str
            Canonical empirical component type name.
        """
        b_types = self.get_partition_components("B")
        if b_types:
            return b_types[0]
        for key, part in self.component_partitions.items():
            if part == "B":
                return key
        return self.component_types[0] if self.component_types else "ObservationUnit"

    def default_hypothesis_component_type(self) -> str:
        """Return the primary theoretical hypothesis component type from this schema.

        Returns
        -------
        str
            Canonical theoretical component type name.
        """
        a_types = self.get_partition_components("A")
        if a_types:
            return a_types[0]
        for key, part in self.component_partitions.items():
            if part == "A":
                return key
        return (
            self.component_types[-1]
            if self.component_types
            else "TheoreticalHypothesis"
        )

    def default_support_relation(self) -> str:
        """Return the canonical dialectical support relation label for this schema.

        Returns
        -------
        str
            Schema-registered positive-polarity argument relation type.
        """
        for rel in self.argument_relation_types:
            if self.get_relation_polarity(rel) > 0 and rel == "SUPPORTS_ARG":
                return rel
        for rel in self.argument_relation_types:
            if self.get_relation_polarity(rel) > 0:
                return rel
        return (
            self.argument_relation_types[0]
            if self.argument_relation_types
            else "SUPPORTS_ARG"
        )

    def default_attack_relation(self) -> str:
        """Return the canonical dialectical attack relation label for this schema.

        Returns
        -------
        str
            Schema-registered negative-polarity argument relation type.
        """
        for rel in self.argument_relation_types:
            if self.get_relation_polarity(rel) < 0 and rel == "ATTACKS":
                return rel
        for rel in self.argument_relation_types:
            if self.get_relation_polarity(rel) < 0:
                return rel
        return (
            self.argument_relation_types[0]
            if self.argument_relation_types
            else "ATTACKS"
        )

    def resolve_relation_type(self, candidate: str) -> str | None:
        """Resolve a candidate relation name or dialectical stance to a configured argument relation.

        Matches candidate names directly against argument_relation_types or dynamically
        maps positive/negative stance labels (e.g. 'SUPPORTS' -> 'SUPPORTS_ARG') based
        on identical polarity alignment.

        Parameters
        ----------
        candidate : str
            Candidate relation or stance identifier.

        Returns
        -------
        str or None
            Matching canonical relation type, or None if unmapped.
        """
        if not candidate:
            return None
        cand_upper = candidate.upper()
        if candidate in self.argument_relation_types:
            return candidate
        if cand_upper in self.argument_relation_types:
            return cand_upper

        cand_pol = self.get_relation_polarity(cand_upper)
        if cand_pol != 0:
            for r in self.argument_relation_types:
                if self.relation_polarities.get(r) == cand_pol:
                    return r
        return None

    def parse_polarity_override(self, polarity: str | None) -> int | None:
        """Parse an optional curation polarity override into a signed polarity.

        Checks the configured ``relation_polarities`` mapping before falling
        back to shorthand stance tokens in ``POLARITY_OVERRIDE_TOKENS``.

        Parameters
        ----------
        polarity : str or None
            Raw polarity override string (e.g. ``"+"``, ``"-"``, ``"NEUTRAL"``,
            or a schema-registered relation label).

        Returns
        -------
        int or None
            ``1`` for positive support, ``-1`` for negative attack, ``0`` for
            neutral, or ``None`` when ``polarity`` is unset, blank, or unknown.
        """
        if polarity is None:
            return None
        raw = polarity.strip()
        if not raw:
            return None
        upper = raw.upper()

        schema_pol: int | None = None
        if raw in self.relation_polarities:
            schema_pol = self.relation_polarities[raw]
        elif upper in self.relation_polarities:
            schema_pol = self.relation_polarities[upper]
        else:
            for rel_key, rel_pol in self.relation_polarities.items():
                if rel_key.upper() == upper:
                    schema_pol = rel_pol
                    break
        if schema_pol is not None:
            if schema_pol > 0:
                return 1
            if schema_pol < 0:
                return -1
            return 0

        return POLARITY_OVERRIDE_TOKENS.get(upper)

    def default_l2_relation_for_polarity(self, polarity: int) -> str:
        """Return the canonical L2 relation label matching ``polarity``.

        Parameters
        ----------
        polarity : int
            Signed epistemic polarity (``> 0`` support, ``< 0`` refute/attack,
            or ``0`` neutral).

        Returns
        -------
        str
            Schema-registered L2 predicate label for the requested polarity.
        """
        if polarity > 0:
            if (
                "SUPPORTS" in self.relation_types
                and self.get_relation_polarity("SUPPORTS") > 0
            ):
                return "SUPPORTS"
            for rel in self.relation_types:
                if self.get_relation_polarity(rel) > 0:
                    return rel
            return self.default_support_relation()
        if polarity < 0:
            if (
                "REFUTES" in self.relation_types
                and self.get_relation_polarity("REFUTES") < 0
            ):
                return "REFUTES"
            for rel in self.relation_types:
                if self.get_relation_polarity(rel) < 0:
                    return rel
            return self.default_attack_relation()
        for rel in self.relation_types:
            if self.get_relation_polarity(rel) == 0:
                return rel
        return self.relation_types[0] if self.relation_types else "RELATED_TO"

    def resolve_relation_override(
        self,
        relation_type: str,
        polarity: str | None = None,
        *,
        layer: Literal["l2", "l3"] = "l3",
    ) -> tuple[str, int | None]:
        """Resolve an effective relation label and signed polarity under this schema.

        Parameters
        ----------
        relation_type : str
            Base curated relation type or ``"REJECTED"``.
        polarity : str or None, optional
            Optional explicit polarity override string.
        layer : {"l2", "l3"}, default "l3"
            Target graph layer used when resolving a fallback relation label
            from a shorthand polarity token.

        Returns
        -------
        tuple of (str, int or None)
            ``(effective_relation_type, resolved_polarity_sign)``.
        """
        if relation_type.strip().upper() == "REJECTED":
            return "REJECTED", None
        sign = self.parse_polarity_override(polarity)
        if sign is None or sign == 0:
            return relation_type, sign

        base_type = relation_type.strip()
        if base_type and self.get_relation_polarity(base_type) == sign:
            return relation_type, sign

        if polarity is not None:
            pol_upper = polarity.strip().upper()
            if self.get_relation_polarity(pol_upper) == sign:
                return pol_upper, sign

        if layer == "l2":
            return self.default_l2_relation_for_polarity(sign), sign
        default_l3 = (
            self.default_support_relation()
            if sign > 0
            else self.default_attack_relation()
        )
        return default_l3, sign

    def is_symmetric_relation(self, relation_type: str) -> bool:
        """Check whether ``relation_type`` is declared symmetric in this schema.

        Parameters
        ----------
        relation_type : str
            Relation or triple predicate label.

        Returns
        -------
        bool
            ``True`` when ``relation_type`` is in ``symmetric_relations``.
        """
        if not relation_type:
            return False
        if relation_type in self.symmetric_relations:
            return True
        upper = relation_type.strip().upper()
        return any(rel.upper() == upper for rel in self.symmetric_relations)

    def get_inverse_relation(self, relation_type: str) -> str | None:
        """Return the declared inverse relation label for ``relation_type``, if any.

        Parameters
        ----------
        relation_type : str
            Relation or triple predicate label.

        Returns
        -------
        str or None
            Declared inverse predicate label, or ``None`` if no inverse exists.
        """
        if not relation_type:
            return None
        if relation_type in self.inverse_relations:
            return self.inverse_relations[relation_type]
        upper = relation_type.strip().upper()
        for forward, inverse in self.inverse_relations.items():
            if forward.upper() == upper:
                return inverse
            if inverse.upper() == upper:
                return forward
        return None

    def is_functional_relation(self, relation_type: str) -> bool:
        """Check whether ``relation_type`` is declared functional in this schema.

        Parameters
        ----------
        relation_type : str
            Relation or triple predicate label.

        Returns
        -------
        bool
            ``True`` when ``relation_type`` is in ``functional_relations``.
        """
        if not relation_type:
            return False
        if relation_type in self.functional_relations:
            return True
        upper = relation_type.strip().upper()
        return any(rel.upper() == upper for rel in self.functional_relations)

    def get_validation_policy(self, rule_id: str) -> SchemaConstraintPolicy | None:
        """Return the configured ``SchemaConstraintPolicy`` for ``rule_id``, if any.

        Parameters
        ----------
        rule_id : str
            Canonical validation rule identifier.

        Returns
        -------
        SchemaConstraintPolicy or None
            Matching policy entry, or ``None`` if not explicitly configured.
        """
        for policy in self.validation_policies:
            if policy.rule_id == rule_id:
                return policy
        return None


DEFAULT_SCHEMA = SchemaConfig()


def validate_schema(schema: SchemaConfig) -> list[SchemaDiagnostic]:
    """Validate TBox well-formedness and internal consistency of ``schema``.

    Performs pure, deterministic checks over declared types, prompt definitions,
    inverse/symmetric/functional axioms, predicate aliases, component partitions,
    domain/range constraints, and disjoint relation pairs without any external
    dependencies.

    Parameters
    ----------
    schema : SchemaConfig
        Ontology schema configuration to validate.

    Returns
    -------
    list of SchemaDiagnostic
        Ordered list of TBox well-formedness diagnostics.
    """
    diagnostics: list[SchemaDiagnostic] = []

    all_relations = set(schema.relation_types) | set(schema.argument_relation_types)
    all_classes = set(schema.node_types) | set(schema.component_types)

    # 1. Missing or blank prompt definitions
    definition_checks: tuple[
        tuple[
            Literal["node", "relation", "component", "arg_relation"],
            list[str],
            dict[str, str],
        ],
        ...,
    ] = (
        ("node", schema.node_types, schema.node_definitions),
        ("relation", schema.relation_types, schema.relation_definitions),
        ("component", schema.component_types, schema.component_definitions),
        (
            "arg_relation",
            schema.argument_relation_types,
            schema.argument_relation_definitions,
        ),
    )
    for item_type, type_list, definitions in definition_checks:
        for item_id in type_list:
            if not definitions.get(item_id, "").strip():
                diagnostics.append(
                    SchemaDiagnostic(
                        code="MISSING_DEFINITION",
                        severity="warning",
                        item_type=item_type,
                        item_id=item_id,
                        message=(
                            f"Missing or blank prompt definition for {item_type} "
                            f"'{item_id}'."
                        ),
                    )
                )

    # 2. Asymmetric or dangling inverse_relations
    for source_rel, inverse_rel in schema.inverse_relations.items():
        source_known = source_rel in all_relations
        inverse_known = inverse_rel in all_relations
        item_type: Literal["relation", "arg_relation"] = (
            "arg_relation"
            if source_rel in schema.argument_relation_types
            and source_rel not in schema.relation_types
            else "relation"
        )
        if not source_known:
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_INVERSE_RELATION",
                    severity="error",
                    item_type=item_type,
                    item_id=source_rel,
                    message=(
                        f"Inverse relation key '{source_rel}' is not declared in "
                        "relation_types or argument_relation_types."
                    ),
                )
            )
        if not inverse_known:
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_INVERSE_RELATION",
                    severity="error",
                    item_type=item_type,
                    item_id=source_rel,
                    message=(
                        f"Inverse target '{inverse_rel}' for '{source_rel}' is not "
                        "declared in relation_types or argument_relation_types."
                    ),
                )
            )
        if schema.inverse_relations.get(inverse_rel) != source_rel:
            diagnostics.append(
                SchemaDiagnostic(
                    code="ASYMMETRIC_INVERSE_RELATION",
                    severity="error",
                    item_type=item_type,
                    item_id=source_rel,
                    message=(
                        f"Inverse mapping '{source_rel}' -> '{inverse_rel}' is "
                        "asymmetric (missing reciprocal entry)."
                    ),
                )
            )

    # 3. Dangling predicate_aliases
    for alias, spec in schema.predicate_aliases.items():
        if spec.canonical is not None and spec.canonical not in all_relations:
            diagnostics.append(
                SchemaDiagnostic(
                    code="DANGLING_PREDICATE_ALIAS",
                    severity="error",
                    item_type="alias",
                    item_id=alias,
                    message=(
                        f"Predicate alias '{alias}' points to unknown canonical "
                        f"relation '{spec.canonical}'."
                    ),
                )
            )

    # 4. Components missing explicit component_partitions
    for comp_type in schema.component_types:
        if comp_type not in schema.component_partitions:
            diagnostics.append(
                SchemaDiagnostic(
                    code="MISSING_COMPONENT_PARTITION",
                    severity="warning",
                    item_type="component",
                    item_id=comp_type,
                    message=(
                        f"Component '{comp_type}' has no explicit partition "
                        "assignment ('A' or 'B') in component_partitions."
                    ),
                )
            )

    # 5. Domain/range constraints referencing unknown relations or classes
    for rel_name, constraint in schema.domain_range_constraints.items():
        rel_item_type: Literal["relation", "arg_relation"] = (
            "arg_relation"
            if rel_name in schema.argument_relation_types
            and rel_name not in schema.relation_types
            else "relation"
        )
        if rel_name not in all_relations:
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_CONSTRAINT_RELATION",
                    severity="error",
                    item_type=rel_item_type,
                    item_id=rel_name,
                    message=(
                        f"Domain/range constraint references unknown relation "
                        f"'{rel_name}'."
                    ),
                )
            )
        for src_type in constraint.source_types:
            if src_type not in all_classes:
                diagnostics.append(
                    SchemaDiagnostic(
                        code="UNKNOWN_CONSTRAINT_TYPE",
                        severity="error",
                        item_type=rel_item_type,
                        item_id=rel_name,
                        message=(
                            f"Domain constraint for '{rel_name}' references unknown "
                            f"source type '{src_type}'."
                        ),
                    )
                )
        for tgt_type in constraint.target_types:
            if tgt_type not in all_classes:
                diagnostics.append(
                    SchemaDiagnostic(
                        code="UNKNOWN_CONSTRAINT_TYPE",
                        severity="error",
                        item_type=rel_item_type,
                        item_id=rel_name,
                        message=(
                            f"Range constraint for '{rel_name}' references unknown "
                            f"target type '{tgt_type}'."
                        ),
                    )
                )

    # 6. Disjoint relations referencing unknown or identical relations
    for rel_a, rel_b in schema.disjoint_relations:
        if rel_a not in all_relations:
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_DISJOINT_RELATION",
                    severity="error",
                    item_type="relation",
                    item_id=rel_a,
                    message=(
                        f"Disjoint relation pair ({rel_a}, {rel_b}) references "
                        f"unknown relation '{rel_a}'."
                    ),
                )
            )
        if rel_b not in all_relations:
            diagnostics.append(
                SchemaDiagnostic(
                    code="UNKNOWN_DISJOINT_RELATION",
                    severity="error",
                    item_type="relation",
                    item_id=rel_b,
                    message=(
                        f"Disjoint relation pair ({rel_a}, {rel_b}) references "
                        f"unknown relation '{rel_b}'."
                    ),
                )
            )
        if rel_a == rel_b:
            diagnostics.append(
                SchemaDiagnostic(
                    code="SELF_DISJOINT_RELATION",
                    severity="error",
                    item_type="relation",
                    item_id=rel_a,
                    message=(
                        f"Relation '{rel_a}' cannot be declared disjoint with itself."
                    ),
                )
            )

    return diagnostics


def compute_schema_fingerprint(schema: SchemaConfig) -> str:
    """Compute the deterministic SHA-256 fingerprint of a ``SchemaConfig``.

    Parameters
    ----------
    schema : SchemaConfig
        Ontology schema configuration to fingerprint.

    Returns
    -------
    str
        64-character lowercase hexadecimal SHA-256 digest.
    """
    return stable_fingerprint(schema.model_dump(mode="json"))


def compute_revision_id(schema: SchemaConfig) -> str:
    """Compute the short 12-character content-addressed revision ID for ``schema``.

    Parameters
    ----------
    schema : SchemaConfig
        Ontology schema configuration to hash.

    Returns
    -------
    str
        12-character hexadecimal prefix of :func:`compute_schema_fingerprint`.
    """
    return compute_schema_fingerprint(schema)[:12]


class SchemaRevision(BaseModel):
    """Immutable content-addressed snapshot of an ontology schema revision.

    Parameters
    ----------
    revision_id : str, optional
        Deterministic 12-character content hash (auto-derived from
        ``schema_config`` if omitted).
    parent_revision_id : str or None, optional
        Preceding revision identifier in the ontology DAG.
    schema_name : str, default 'default'
        Named ontology stream (e.g. ``'default'``, ``'scierc'``).
    created_at : str, optional
        UTC ISO 8601 creation timestamp.
    message : str, default ''
        Concise human or system commit summary.
    source : Literal['studio', 'cli', 'sdk', 'reset'], default 'studio'
        Origin of the schema revision.
    schema_config : SchemaConfig
        Full immutable ontology snapshot.
    """

    model_config = ConfigDict(frozen=True)

    revision_id: str = ""
    parent_revision_id: str | None = None
    schema_name: str = "default"
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    message: str = ""
    source: Literal["studio", "cli", "sdk", "reset"] = "studio"
    schema_config: SchemaConfig

    @model_validator(mode="after")
    def _populate_revision_id(self) -> SchemaRevision:
        """Populate ``revision_id`` from ``schema_config`` when omitted."""
        if not self.revision_id:
            object.__setattr__(
                self, "revision_id", compute_revision_id(self.schema_config)
            )
        return self


class SchemaFieldDiff(BaseModel):
    """Single item-level or schema-level structural difference between revisions.

    Parameters
    ----------
    field : str
        ``SchemaConfig`` field name where the change occurred.
    item_type : str
        Ontology item category (``'node'``, ``'relation'``, ``'component'``,
        ``'arg_relation'``, ``'alias'``, or ``'schema'``).
    item_id : str
        Identifier of the affected ontology item or scalar field.
    change_type : Literal['added', 'removed', 'modified']
        Nature of the structural change.
    before : Any, optional
        Value prior to the revision (``None`` when added).
    after : Any, optional
        Value after the revision (``None`` when removed).
    """

    model_config = ConfigDict(frozen=True)

    field: str
    item_type: str
    item_id: str
    change_type: Literal["added", "removed", "modified"]
    before: Any = None
    after: Any = None


def _resolve_relation_item_type(
    rel_id: str, before: SchemaConfig, after: SchemaConfig
) -> str:
    """Classify a relation identifier as ``'arg_relation'`` or ``'relation'``."""
    if (
        rel_id in before.argument_relation_types
        or rel_id in after.argument_relation_types
        or rel_id in before.argument_relation_definitions
        or rel_id in after.argument_relation_definitions
    ):
        return "arg_relation"
    return "relation"


def diff_schema_revisions(
    before: SchemaConfig, after: SchemaConfig
) -> list[SchemaFieldDiff]:
    """Compute deterministic structural diffs between two ``SchemaConfig`` snapshots.

    Parameters
    ----------
    before : SchemaConfig
        Baseline schema snapshot.
    after : SchemaConfig
        Target schema snapshot.

    Returns
    -------
    list of SchemaFieldDiff
        Ordered list of structural differences between ``before`` and ``after``.
    """
    diffs: list[SchemaFieldDiff] = []

    if before.version != after.version:
        diffs.append(
            SchemaFieldDiff(
                field="version",
                item_type="schema",
                item_id="version",
                change_type="modified",
                before=before.version,
                after=after.version,
            )
        )

    list_specs: tuple[tuple[str, str], ...] = (
        ("node_types", "node"),
        ("relation_types", "relation"),
        ("component_types", "component"),
        ("argument_relation_types", "arg_relation"),
        ("scope_types", "schema"),
        ("epistemic_statuses", "schema"),
    )
    for field_name, item_type in list_specs:
        before_items: list[str] = (
            before.node_types
            if field_name == "node_types"
            else before.relation_types
            if field_name == "relation_types"
            else before.component_types
            if field_name == "component_types"
            else before.argument_relation_types
            if field_name == "argument_relation_types"
            else before.scope_types
            if field_name == "scope_types"
            else before.epistemic_statuses
        )
        after_items: list[str] = (
            after.node_types
            if field_name == "node_types"
            else after.relation_types
            if field_name == "relation_types"
            else after.component_types
            if field_name == "component_types"
            else after.argument_relation_types
            if field_name == "argument_relation_types"
            else after.scope_types
            if field_name == "scope_types"
            else after.epistemic_statuses
        )
        before_set = set(before_items)
        after_set = set(after_items)
        for item in after_items:
            if item not in before_set:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=item_type,
                        item_id=item,
                        change_type="added",
                        before=None,
                        after=item,
                    )
                )
        for item in before_items:
            if item not in after_set:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=item_type,
                        item_id=item,
                        change_type="removed",
                        before=item,
                        after=None,
                    )
                )

    dict_specs: tuple[tuple[str, str | None], ...] = (
        ("node_definitions", "node"),
        ("relation_definitions", "relation"),
        ("component_definitions", "component"),
        ("argument_relation_definitions", "arg_relation"),
        ("relation_polarities", None),
        ("component_partitions", "component"),
        ("component_partition_aliases", "component"),
        ("inverse_relations", None),
    )
    for field_name, fixed_item_type in dict_specs:
        before_map: dict[str, Any] = (
            before.node_definitions
            if field_name == "node_definitions"
            else before.relation_definitions
            if field_name == "relation_definitions"
            else before.component_definitions
            if field_name == "component_definitions"
            else before.argument_relation_definitions
            if field_name == "argument_relation_definitions"
            else before.relation_polarities
            if field_name == "relation_polarities"
            else before.component_partitions
            if field_name == "component_partitions"
            else before.component_partition_aliases
            if field_name == "component_partition_aliases"
            else before.inverse_relations
        )
        after_map: dict[str, Any] = (
            after.node_definitions
            if field_name == "node_definitions"
            else after.relation_definitions
            if field_name == "relation_definitions"
            else after.component_definitions
            if field_name == "component_definitions"
            else after.argument_relation_definitions
            if field_name == "argument_relation_definitions"
            else after.relation_polarities
            if field_name == "relation_polarities"
            else after.component_partitions
            if field_name == "component_partitions"
            else after.component_partition_aliases
            if field_name == "component_partition_aliases"
            else after.inverse_relations
        )
        for key in sorted(set(before_map) | set(after_map)):
            in_before = key in before_map
            in_after = key in after_map
            resolved_type = fixed_item_type or _resolve_relation_item_type(
                key, before, after
            )
            if not in_before and in_after:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="added",
                        before=None,
                        after=after_map[key],
                    )
                )
            elif in_before and not in_after:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="removed",
                        before=before_map[key],
                        after=None,
                    )
                )
            elif before_map[key] != after_map[key]:
                diffs.append(
                    SchemaFieldDiff(
                        field=field_name,
                        item_type=resolved_type,
                        item_id=key,
                        change_type="modified",
                        before=before_map[key],
                        after=after_map[key],
                    )
                )

    set_specs: tuple[str, ...] = ("symmetric_relations", "functional_relations")
    for field_name in set_specs:
        before_rel_set = (
            before.symmetric_relations
            if field_name == "symmetric_relations"
            else before.functional_relations
        )
        after_rel_set = (
            after.symmetric_relations
            if field_name == "symmetric_relations"
            else after.functional_relations
        )
        for rel in sorted(after_rel_set - before_rel_set):
            diffs.append(
                SchemaFieldDiff(
                    field=field_name,
                    item_type=_resolve_relation_item_type(rel, before, after),
                    item_id=rel,
                    change_type="added",
                    before=False,
                    after=True,
                )
            )
        for rel in sorted(before_rel_set - after_rel_set):
            diffs.append(
                SchemaFieldDiff(
                    field=field_name,
                    item_type=_resolve_relation_item_type(rel, before, after),
                    item_id=rel,
                    change_type="removed",
                    before=True,
                    after=False,
                )
            )

    for key in sorted(set(before.predicate_aliases) | set(after.predicate_aliases)):
        in_before = key in before.predicate_aliases
        in_after = key in after.predicate_aliases
        before_val = (
            before.predicate_aliases[key].model_dump(mode="json") if in_before else None
        )
        after_val = (
            after.predicate_aliases[key].model_dump(mode="json") if in_after else None
        )
        if not in_before and in_after:
            diffs.append(
                SchemaFieldDiff(
                    field="predicate_aliases",
                    item_type="alias",
                    item_id=key,
                    change_type="added",
                    before=None,
                    after=after_val,
                )
            )
        elif in_before and not in_after:
            diffs.append(
                SchemaFieldDiff(
                    field="predicate_aliases",
                    item_type="alias",
                    item_id=key,
                    change_type="removed",
                    before=before_val,
                    after=None,
                )
            )
        elif before_val != after_val:
            diffs.append(
                SchemaFieldDiff(
                    field="predicate_aliases",
                    item_type="alias",
                    item_id=key,
                    change_type="modified",
                    before=before_val,
                    after=after_val,
                )
            )

    return diffs


def get_support_relations(schema: SchemaConfig | None = None) -> list[str]:
    """Retrieve all relations with positive support polarity (+1).

    Parameters
    ----------
    schema : SchemaConfig or None, default None
        Schema configuration instance. If None, uses DEFAULT_SCHEMA.

    Returns
    -------
    list of str
        Relation names with polarity +1.
    """
    s = schema or DEFAULT_SCHEMA
    return s.get_support_relations()


def get_attack_relations(schema: SchemaConfig | None = None) -> list[str]:
    """Retrieve all relations with negative attack polarity (-1).

    Parameters
    ----------
    schema : SchemaConfig or None, default None
        Schema configuration instance. If None, uses DEFAULT_SCHEMA.

    Returns
    -------
    list of str
        Relation names with polarity -1.
    """
    s = schema or DEFAULT_SCHEMA
    return s.get_attack_relations()


def get_dialectical_relations(schema: SchemaConfig | None = None) -> list[str]:
    """Retrieve all relations with dialectical (non-zero) polarity.

    Parameters
    ----------
    schema : SchemaConfig or None, default None
        Schema configuration instance. If None, uses DEFAULT_SCHEMA.

    Returns
    -------
    list of str
        Relation names with non-zero polarity (+1 or -1).
    """
    s = schema or DEFAULT_SCHEMA
    return s.get_relations_with_polarity()
