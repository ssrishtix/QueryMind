from datetime import datetime
from typing import Literal
from urllib.parse import quote_plus

from pydantic import BaseModel, Field


class ConnectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    db_type: Literal["postgresql", "mysql"]
    host: str
    port: int
    database: str
    username: str
    password: str

    def build_connection_string(self) -> str:
        """Build a DSN string from the connection parameters."""
        user = quote_plus(self.username)
        password = quote_plus(self.password)
        return f"{self.db_type}://{user}:{password}@{self.host}:{self.port}/{self.database}"


class ConnectResponse(BaseModel):
    id: int
    name: str
    db_type: str
    created_at: datetime
    message: str


class TestConnectionResponse(BaseModel):
    success: bool
    message: str
    db_type: str | None = None
    table_count: int | None = None
