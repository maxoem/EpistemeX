from abc import ABC, abstractmethod
from collections.abc import Sequence

from episteme_contracts.evaluation import ConformalDecisionRecord

from episteme_pipeline.artifacts.models import ArtifactEnvelope, ArtifactPayload


class ArtifactStoreProtocol(ABC):
    """Durable storage for run-scoped artifacts, independent of graph projection."""

    @abstractmethod
    async def write_artifact(
        self, artifact: ArtifactEnvelope[ArtifactPayload]
    ) -> None: ...

    @abstractmethod
    async def get_artifact(
        self, artifact_id: str
    ) -> ArtifactEnvelope[ArtifactPayload] | None: ...

    @abstractmethod
    async def list_run_artifacts(
        self, run_id: str
    ) -> list[ArtifactEnvelope[ArtifactPayload]]: ...

    async def write_conformal_decisions(
        self, run_id: str, records: Sequence[ConformalDecisionRecord]
    ) -> None:
        """Persist per-item conformal triage records for ``run_id``.

        Parameters
        ----------
        run_id : str
            Run identifier owning the decision records.
        records : Sequence of ConformalDecisionRecord
            Ordered conformal decision records emitted during the run.
        """
        del run_id, records

    async def list_conformal_decisions(
        self, run_id: str
    ) -> list[ConformalDecisionRecord]:
        """Load persisted per-item conformal triage records for ``run_id``.

        Parameters
        ----------
        run_id : str
            Target run identifier.

        Returns
        -------
        list of ConformalDecisionRecord
            Persisted conformal decision records for ``run_id``.
        """
        del run_id
        return []
