from abc import ABC, abstractmethod
from datetime import datetime, timezone


class BaseConnector(ABC):
    """Abstract base class for database connectors."""

    def __init__(self, connection_string: str):
        self._connection_string = connection_string
        self._connection = None

    @property
    def is_connected(self) -> bool:
        """Return whether the connector currently has an active connection."""
        return self._is_connection_alive()

    @abstractmethod
    def _is_connection_alive(self) -> bool:
        """Check if the underlying driver connection is still open."""

    @abstractmethod
    def connect(self) -> None:
        """Open a connection to the database."""

    @abstractmethod
    def disconnect(self) -> None:
        """Close the database connection cleanly."""

    @abstractmethod
    def test_connection(self) -> bool:
        """Verify connectivity by running a simple query. Returns True on success."""

    @abstractmethod
    def introspect_schema(self) -> dict:
        """
        Introspect the database schema and return structured metadata.

        Returns a dict with tables, db_type, and introspected_at timestamp.
        """

    @abstractmethod
    def execute_query(self, sql: str) -> list[dict]:
        """
        Execute a read-only SQL query and return results as a list of dicts.

        Enforces a hard limit of 10000 rows.
        """

    def _build_schema_response(self, tables: list[dict], db_type: str) -> dict:
        """Build the standard introspection response shape."""
        return {
            "tables": tables,
            "db_type": db_type,
            "introspected_at": datetime.now(timezone.utc).isoformat(),
        }
