import re
from urllib.parse import unquote, urlparse

import psycopg2
import psycopg2.extras

from connectors.base import BaseConnector
from core.exceptions import ConnectorError

_ROW_LIMIT = 10000


def _parse_connection_string(connection_string: str) -> dict:
    """Parse a postgresql:// DSN into connection parameters."""
    parsed = urlparse(connection_string)
    if parsed.scheme not in ("postgresql", "postgres"):
        raise ConnectorError(f"Invalid PostgreSQL connection string scheme: {parsed.scheme}")

    database = parsed.path.lstrip("/")
    if not database:
        raise ConnectorError("PostgreSQL connection string must include a database name")

    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 5432,
        "dbname": database,
        "user": unquote(parsed.username) if parsed.username else None,
        "password": unquote(parsed.password) if parsed.password else None,
    }


def _apply_row_limit(sql: str, limit: int = _ROW_LIMIT) -> str:
    """Append LIMIT clause if the SQL does not already contain one."""
    if re.search(r"\bLIMIT\b", sql, re.IGNORECASE):
        return sql
    return f"{sql.rstrip().rstrip(';')} LIMIT {limit}"


class PostgresConnector(BaseConnector):
    """PostgreSQL database connector using psycopg2."""

    def __init__(self, connection_string: str):
        super().__init__(connection_string)
        self._params = _parse_connection_string(connection_string)

    def _is_connection_alive(self) -> bool:
        return self._connection is not None and not self._connection.closed

    def connect(self) -> None:
        """Parse the connection string, open a psycopg2 connection, and set autocommit."""
        try:
            self._connection = psycopg2.connect(**self._params)
            self._connection.autocommit = True
        except psycopg2.Error as exc:
            raise ConnectorError(
                f"Failed to connect to PostgreSQL at {self._params['host']}:{self._params['port']}: {exc}",
                original_error=exc,
            ) from exc

    def disconnect(self) -> None:
        """Close the psycopg2 connection cleanly."""
        if self._connection is not None and not self._connection.closed:
            try:
                self._connection.close()
            except psycopg2.Error as exc:
                raise ConnectorError("Failed to disconnect from PostgreSQL", original_error=exc) from exc
            finally:
                self._connection = None

    def test_connection(self) -> bool:
        """Run SELECT 1 to verify the connection is working."""
        try:
            if not self.is_connected:
                self.connect()
            with self._connection.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
            return True
        except psycopg2.Error as exc:
            raise ConnectorError("PostgreSQL connection test failed", original_error=exc) from exc

    def introspect_schema(self) -> dict:
        """Introspect tables in the public schema via information_schema and pg_stat_user_tables."""
        try:
            if not self.is_connected:
                self.connect()

            tables: list[dict] = []

            with self._connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_type = 'BASE TABLE'
                    ORDER BY table_name
                    """
                )
                table_names = [row["table_name"] for row in cur.fetchall()]

                if not table_names:
                    return self._build_schema_response([], "postgresql")

                cur.execute(
                    """
                    SELECT table_name, column_name, data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    ORDER BY table_name, ordinal_position
                    """
                )
                columns_by_table: dict[str, list[dict]] = {name: [] for name in table_names}
                for row in cur.fetchall():
                    columns_by_table[row["table_name"]].append(
                        {
                            "name": row["column_name"],
                            "type": row["data_type"],
                            "nullable": row["is_nullable"] == "YES",
                            "primary_key": False,
                        }
                    )

                cur.execute(
                    """
                    SELECT kcu.table_name, kcu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    WHERE tc.table_schema = 'public'
                      AND tc.constraint_type = 'PRIMARY KEY'
                    """
                )
                for row in cur.fetchall():
                    for col in columns_by_table.get(row["table_name"], []):
                        if col["name"] == row["column_name"]:
                            col["primary_key"] = True

                cur.execute(
                    """
                    SELECT
                        kcu.table_name,
                        kcu.column_name,
                        ccu.table_name AS references_table,
                        ccu.column_name AS references_column
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name = tc.constraint_name
                     AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                      AND tc.table_schema = 'public'
                    """
                )
                fks_by_table: dict[str, list[dict]] = {name: [] for name in table_names}
                for row in cur.fetchall():
                    fks_by_table[row["table_name"]].append(
                        {
                            "column": row["column_name"],
                            "references_table": row["references_table"],
                            "references_column": row["references_column"],
                        }
                    )

                cur.execute(
                    """
                    SELECT relname, reltuples::bigint AS row_estimate
                    FROM pg_stat_user_tables
                    WHERE schemaname = 'public'
                    """
                )
                row_counts = {row["relname"]: int(row["row_estimate"] or 0) for row in cur.fetchall()}

                for table_name in table_names:
                    tables.append(
                        {
                            "name": table_name,
                            "columns": columns_by_table.get(table_name, []),
                            "foreign_keys": fks_by_table.get(table_name, []),
                            "row_count_estimate": row_counts.get(table_name, 0),
                        }
                    )

            return self._build_schema_response(tables, "postgresql")

        except psycopg2.Error as exc:
            raise ConnectorError("Failed to introspect PostgreSQL schema", original_error=exc) from exc

    def execute_query(self, sql: str) -> list[dict]:
        """Execute SQL in a read-only transaction and return up to 10000 rows as dicts."""
        try:
            if not self.is_connected:
                self.connect()

            sql = _apply_row_limit(sql)
            prev_autocommit = self._connection.autocommit
            self._connection.autocommit = False

            try:
                with self._connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                    cur.execute("BEGIN READ ONLY")
                    cur.execute(sql)
                    if cur.description is None:
                        return []
                    rows = cur.fetchmany(_ROW_LIMIT)
                    self._connection.commit()
                    return [dict(row) for row in rows]
            finally:
                self._connection.autocommit = prev_autocommit

        except psycopg2.Error as exc:
            if self._connection is not None:
                self._connection.rollback()
                self._connection.autocommit = True
            raise ConnectorError(f"PostgreSQL query execution failed: {exc}", original_error=exc) from exc
