"""Shared deterministic test fixtures for ``episteme-eval`` unit and integration tests."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Any

import pytest


class MockHashEmbeddingModel:
    """Deterministic SHA-256 hash-based embedding model strictly for offline tests."""

    def __init__(self, dim: int = 32) -> None:
        """Initialize the deterministic hash embedding model."""
        self.dim = dim

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint."""
        return {"class": "MockHashEmbeddingModel", "dim": self.dim}

    def _embed(self, text: str) -> list[float]:
        """Encode ``text`` into a unit-norm hashed bag-of-words vector."""
        vec = [0.0] * self.dim
        tokens = [t.lower() for t in text.split() if t.strip()]
        if not tokens:
            vec[0] = 1.0
            return vec
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    async def aget_text_embedding(self, text: str) -> list[float]:
        """Asynchronously embed a single text string."""
        return self._embed(text)

    async def aget_text_embedding_batch(self, texts: list[str]) -> list[list[float]]:
        """Asynchronously embed a batch of text strings."""
        return [self._embed(t) for t in texts]


class MockNLIVerifier:
    """Deterministic lexical-entailment ``NLIVerifier`` for offline OWA sieve tests."""

    def __init__(self, *, id_tag: str = "mock-nli-v1") -> None:
        """Initialize the deterministic NLI verifier."""
        self.id_tag = id_tag

    def fingerprint(self) -> dict[str, Any]:
        """Return deterministic fingerprint."""
        return {"class": "MockNLIVerifier", "id_tag": self.id_tag}

    def predict_nli(
        self, pairs: Sequence[tuple[str, str]]
    ) -> Sequence[tuple[float, float, float]]:
        """Score ``(premise, hypothesis)`` pairs deterministically."""
        out: list[tuple[float, float, float]] = []
        for premise, hypothesis in pairs:
            prem_low = premise.lower()
            hyp_low = hypothesis.lower()
            if "does not" in hyp_low or "fabricated" in hyp_low:
                out.append((0.05, 0.15, 0.80))
                continue
            prem_toks = set(prem_low.replace(".", " ").split())
            hyp_toks = [t for t in hyp_low.replace(".", " ").split() if len(t) > 2]
            overlap = (
                sum(1 for t in hyp_toks if t in prem_toks) / float(len(hyp_toks))
                if hyp_toks
                else 0.0
            )
            # Check ordered directional cues when premise states "<subj> ... <obj>"
            words = [w.strip(".,") for w in hyp_low.split()]
            if len(words) >= 2:
                first_pos = prem_low.find(words[0])
                last_pos = prem_low.find(words[-1])
                ordered_bonus = (
                    0.25
                    if (first_pos != -1 and last_pos != -1 and first_pos < last_pos)
                    else -0.25
                )
            else:
                ordered_bonus = 0.0
            ent = max(0.05, min(0.95, 0.45 * overlap + 0.35 + ordered_bonus))
            contra = max(0.02, min(0.90, 0.90 - ent))
            neu = max(0.0, 1.0 - ent - contra)
            total = ent + neu + contra
            out.append((ent / total, neu / total, contra / total))
        return out


@pytest.fixture
def mock_embedding_model() -> MockHashEmbeddingModel:
    """Return a deterministic offline ``EmbeddingModel`` fixture."""
    return MockHashEmbeddingModel()


@pytest.fixture
def mock_nli_verifier() -> MockNLIVerifier:
    """Return a deterministic offline ``NLIVerifier`` fixture."""
    return MockNLIVerifier()
