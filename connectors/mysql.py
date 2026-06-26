import re
from urllib.parse import unquote, urlparse

import mysql.connector
from mysql.connector import Error as MySQLError

from connectors.base import BaseConnector
from core.exceptions import ConnectorError

_ROW_LIMIT = 10000


def _parse_connection_string(connection_string: str) -> dict:
    """Parse a mysql:// DSN into connection parameters."""
    parsed = urlparse(connection_string)
    if parsed.scheme != "mysql":
        raise ConnectorError(f"Invalid MySQL connection string scheme: {parsed.scheme}")

    database = parsed.path.lstrip("/")
    if not database:
        raise ConnectorError("MySQL connection string must include a database name")

    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 3306,
        "database": database,
        "user": unquote(parsed.username) if parsed.username else None,
        "password": unquote(parsed.password) if parsed.password else None,
    }


def _apply_row_limit(sql: str, limit: int = _ROW_LIMIT) -> str:
    """Append LIMIT clause if the SQL does not already contain one."""
    if re.search(r"\bLIMIT\b", sql, re.IGNORECASE):
        return sql
    return f"{sql.rstrip().rstrip(';')} LIMIT {limit}"


class MySQLConnector(BaseConnector):
    """MySQL database connector using mysql-connector-python."""

    def __init__(self, connection_string: str):
        super().__init__(connection_string)
        self._params = _parse_connection_string(connection_string)

    def _is_connection_alive(self) -> bool:
        return self._connection is not None and self._connection.is_connected()

    def connect(self) -> None:
        """Open a mysql-connector connection to the database."""
        try:
            self._connection = mysql.connector.connect(**self._params)
            self._connection.autocommit = True
        except MySQLError as exc:
            raise ConnectorError(
                f"Failed to connect to MySQL at {self._params['host']}:{self._params['port']}: {exc}",
                original_error=exc,
            ) from exc

    def disconnect(self) -> None:
        """Close the mysql-connector connection cleanly."""
        if self._connection is not None:
            try:
                if self._connection.is_connected():
                    self._connection.close()
            except MySQLError as exc:
                raise ConnectorError("Failed to disconnect from MySQL", original_error=exc) from exc
            finally:
                self._connection = None

    def test_connection(self) -> bool:
        """Run SELECT 1 to verify the connection is working."""
        try:
            if not self.is_connected:
                self.connect()
            cursor = self._connection.cursor()
            try:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            finally:
                cursor.close()
            return True
        except MySQLError as exc:
            raise ConnectorError("MySQL connection test failed", original_error=exc) from exc

    def introspect_schema(self) -> dict:
        """Introspect tables in the target database via information_schema."""
        try:
            if not self.is_connected:
                self.connect()

            database = self._params["database"]
            tables: list[dict] = []
            cursor = self._connection.cursor(dictionary=True)

            try:
                cursor.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = %s
                      AND table_type = 'BASE TABLE'
                    ORDER BY table_name
                    """,
                    (database,),
                )
                table_names = [row["table_name"] for row in cursor.fetchall()]

                if not table_names:
                    return self._build_schema_response([], "mysql")

                cursor.execute(
                    """
                    SELECT table_name, column_name, data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = %s
                    ORDER BY table_name, ordinal_position
                    """,
                    (database,),
                )
                columns_by_table: dict[str, list[dict]] = {name: [] for name in table_names}
                for row in cursor.fetchall():
                    columns_by_table[row["table_name"]].append(
                        {
                            "name": row["column_name"],
                            "type": row["data_type"],
                            "nullable": row["is_nullable"] == "YES",
                            "primary_key": False,
                        }
                    )

                cursor.execute(
                    """
                    SELECT kcu.table_name, kcu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    WHERE tc.table_schema = %s
                      AND tc.constraint_type = 'PRIMARY KEY'
                    """,
                    (database,),
                )
                for row in cursor.fetchall():
                    for col in columns_by_table.get(row["table_name"], []):
                        if col["name"] == row["column_name"]:
                            col["primary_key"] = True

                cursor.execute(
                    """
                    SELECT
                        kcu.table_name,
                        kcu.column_name,
                        kcu.referenced_table_name AS references_table,
                        kcu.referenced_column_name AS references_column
                    FROM information_schema.key_column_usage kcu
                    JOIN information_schema.referential_constraints rc
                      ON kcu.constraint_name = rc.constraint_name
                     AND kcu.table_schema = rc.constraint_schema
                    WHERE kcu.table_schema = %s
                      AND kcu.referenced_table_name IS NOT NULL
                    """,
                    (database,),
                )
                fks_by_table: dict[str, list[dict]] = {name: [] for name in table_names}
                for row in cursor.fetchall():
                    fks_by_table[row["table_name"]].append(
                        {
                            "column": row["column_name"],
                            "references_table": row["references_table"],
                            "references_column": row["references_column"],
                        }
                    )

                cursor.execute(
                    """
                    SELECT table_name, table_rows
                    FROM information_schema.tables
                    WHERE table_schema = %s
                      AND table_type = 'BASE TABLE'
                    """,
                    (database,),
                )
                row_counts = {
                    row["table_name"]: int(row["table_rows"] or 0) for row in cursor.fetchall()
                }

                for table_name in table_names:
                    tables.append(
                        {
                            "name": table_name,
                            "columns": columns_by_table.get(table_name, []),
                            "foreign_keys": fks_by_table.get(table_name, []),
                            "row_count_estimate": row_counts.get(table_name, 0),
                        }
                    )

            finally:
                cursor.close()

            return self._build_schema_response(tables, "mysql")

        except MySQLError as exc:
            raise ConnectorError("Failed to introspect MySQL schema", original_error=exc) from exc

    def execute_query(self, sql: str) -> list[dict]:
        """Execute SQL and return up to 10000 rows as dicts using a read-only session when possible."""
        try:
            if not self.is_connected:
                self.connect()

            sql = _apply_row_limit(sql)
            cursor = self._connection.cursor(dictionary=True)

            try:
                try:
                    cursor.execute("SET SESSION TRANSACTION READ ONLY")
                except MySQLError:
                    pass

                cursor.execute(sql)
                if cursor.description is None:
                    return []
                rows = cursor.fetchmany(_ROW_LIMIT)
                return list(rows)
            finally:
                cursor.close()

        except MySQLError as exc:
            raise ConnectorError(f"MySQL query execution failed: {exc}", original_error=exc) from exc
