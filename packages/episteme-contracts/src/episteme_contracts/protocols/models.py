"""Pure model and scorer protocol contracts (EmbeddingModel, CrossEncoder, RelationReranker)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from episteme_contracts.domain import L2Entity, SubGraph
from episteme_contracts.fingerprint import Fingerprintable


class RelationReranker(Fingerprintable, ABC):
    """
    Scores the likelihood of a relationship existing between two entities
    based on their contextual subgraph envelopes.

    Note: This is distinct from the CrossEncoder protocol. While a CrossEncoder
    operates on raw text pairs, a RelationReranker operates on domain objects
    (L2Entity, SubGraph) to support structural (e.g. GNN) and non-textual rerankers.

    A text cross-encoder can be lifted into this interface via a runtime
    cross-encoder adapter (such as ``CrossEncoderRelationReranker``).
    Do not rely on a single object happening to satisfy both interfaces — wire
    the two slots explicitly at the composition root.
    """

    max_length: int | None = None

    @abstractmethod
    async def score_relation(
        self,
        entity_a: L2Entity,
        env_a: SubGraph,
        entity_b: L2Entity,
        env_b: SubGraph,
    ) -> float: ...

    def describe_relation_input(
        self,
        entity_a: L2Entity,
        env_a: SubGraph,
        entity_b: L2Entity,
        env_b: SubGraph,
    ) -> dict[str, object]:
        """Summarize the current reranker input without executing inference.

        Parameters
        ----------
        entity_a : L2Entity
            Query-side entity.
        env_a : SubGraph
            Query-side envelope.
        entity_b : L2Entity
            Document-side entity.
        env_b : SubGraph
            Document-side envelope.

        Returns
        -------
        dict[str, object]
            Size metadata for the reranker query/document pair, or an empty
            dictionary when the implementation relies on caller fallback.
        """
        return {}


@runtime_checkable
class CrossEncoder(Protocol):
    """Protocol for cross-encoders predicting a relevance score for text pairs.

    Score domain
    ------------
    ``predict`` must return **probability-like scores in ``[0, 1]``** (i.e. an
    activation such as sigmoid has already been applied). The pipeline compares
    these scores against configured thresholds
    (``Phase2Config.linking_confidence_threshold``, ``Phase3Config.reranker_threshold``)
    that are expressed as probabilities. A model returning raw logits will make
    those thresholds meaningless — consumers apply score normalization
    helpers (e.g., ``normalize_scores``) to detect and correct that case.

    Returns a sequence of floats aligned with ``pairs``; a numpy array or torch
    tensor is acceptable since both are sequences of floats, but consumers must
    not rely on array-only APIs (``.argmax()`` etc.).
    """

    def predict(self, pairs: Sequence[tuple[str, str]]) -> Sequence[float]: ...


@runtime_checkable
class EmbeddingModel(Protocol):
    """Protocol for vector embedding models.

    The single embedding contract used throughout the pipeline: asynchronous,
    returning plain ``list[float]`` vectors.

    A llama-index ``BaseEmbedding`` (``LiteLLMEmbedding``, ``OllamaEmbedding``,
    ...) satisfies this natively. Synchronous, tensor-returning local models are
    adapted via an async thread-offloading wrapper (e.g.,
    ``SyncEncoderEmbeddingModel``).

    Implementations must return vectors of a consistent dimensionality; the
    Neo4j vector indexes are created against that dimension.
    """

    async def aget_text_embedding(self, text: str) -> list[float]: ...

    async def aget_text_embedding_batch(
        self, texts: list[str]
    ) -> list[list[float]]: ...
