"""Port defining content-addressed ontology schema revision persistence."""

from __future__ import annotations

from typing import Literal, Protocol

from episteme_contracts.schema import SchemaConfig
from episteme_contracts.schema_revisions import SchemaRevision


class OntologyRegistryPort(Protocol):
    """Hexagonal port for immutable ontology schema revision storage and rollback."""

    async def get_head(self, schema_name: str = "default") -> SchemaRevision | None:
        """Return the active head revision for ``schema_name``, if initialized.

        Parameters
        ----------
        schema_name : str, default 'default'
            Named ontology stream identifier.

        Returns
        -------
        SchemaRevision or None
            Current head revision, or ``None`` if no revisions exist.
        """
        ...

    async def get_revision(self, revision_id: str) -> SchemaRevision | None:
        """Fetch an immutable schema revision snapshot by its identifier.

        Parameters
        ----------
        revision_id : str
            Content-addressed revision identifier.

        Returns
        -------
        SchemaRevision or None
            Stored revision snapshot, or ``None`` if not found.
        """
        ...

    async def list_revisions(
        self, schema_name: str = "default"
    ) -> list[SchemaRevision]:
        """List all revisions for ``schema_name`` in chronological order.

        Parameters
        ----------
        schema_name : str, default 'default'
            Named ontology stream identifier.

        Returns
        -------
        list of SchemaRevision
            Ordered revision snapshots from oldest to newest.
        """
        ...

    async def commit_revision(
        self,
        schema: SchemaConfig,
        *,
        schema_name: str = "default",
        message: str = "",
        source: Literal["studio", "cli", "sdk", "reset"] = "studio",
        parent_revision_id: str | None = None,
    ) -> SchemaRevision:
        """Persist a new immutable schema revision and advance the stream head.

        Parameters
        ----------
        schema : SchemaConfig
            Full ontology schema snapshot to commit.
        schema_name : str, default 'default'
            Named ontology stream identifier.
        message : str, default ''
            Concise commit summary.
        source : Literal['studio', 'cli', 'sdk', 'reset'], default 'studio'
            Origin of the schema mutation.
        parent_revision_id : str or None, optional
            Explicit parent revision ID (defaults to current stream head).

        Returns
        -------
        SchemaRevision
            Committed immutable revision (or existing head if unchanged).
        """
        ...

    async def rollback_to_revision(
        self,
        revision_id: str,
        *,
        schema_name: str = "default",
        message: str | None = None,
        source: Literal["studio", "cli", "sdk", "reset"] = "studio",
    ) -> SchemaRevision:
        """Create a new head revision restoring the snapshot of ``revision_id``.

        Parameters
        ----------
        revision_id : str
            Target historical revision identifier to restore.
        schema_name : str, default 'default'
            Named ontology stream identifier.
        message : str or None, optional
            Optional commit message override.
        source : Literal['studio', 'cli', 'sdk', 'reset'], default 'studio'
            Origin of the restore operation.

        Returns
        -------
        SchemaRevision
            Newly committed head revision with full history preserved.
        """
        ...
