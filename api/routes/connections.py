import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from connectors.mysql import MySQLConnector
from connectors.postgres import PostgresConnector
from core.database import get_db
from core.encryption import decrypt_string, encrypt_string
from core.exceptions import ConnectorError, EncryptionError
from models.tenant import Tenant
from schemas.tenant import ConnectRequest, ConnectResponse, TestConnectionResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["connections"])


def _get_connector(db_type: str, connection_string: str):
    if db_type == "postgresql":
        return PostgresConnector(connection_string)
    if db_type == "mysql":
        return MySQLConnector(connection_string)
    raise ConnectorError(f"Unsupported database type: {db_type}")


@router.post("/connect", response_model=ConnectResponse)
def connect_database(request: ConnectRequest, db: Session = Depends(get_db)) -> ConnectResponse:
    """Test a database connection, encrypt credentials, and save the tenant."""
    connection_string = request.build_connection_string()
    connector = _get_connector(request.db_type, connection_string)

    try:
        connector.connect()
        connector.test_connection()
    except ConnectorError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    finally:
        connector.disconnect()

    try:
        encrypted_dsn = encrypt_string(connection_string)
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    tenant = Tenant(
        name=request.name,
        db_type=request.db_type,
        encrypted_connection_string=encrypted_dsn,
    )
    db.add(tenant)
    db.commit()
    db.refresh(tenant)

    logger.info("Saved tenant connection: name=%s db_type=%s", tenant.name, tenant.db_type)

    try:
        connector = _get_connector(tenant.db_type, connection_string)
        connector.connect()
        schema = connector.introspect_schema()
        logger.info(
            "Schema introspection for tenant %s (%s): %d tables",
            tenant.name,
            tenant.db_type,
            len(schema.get("tables", [])),
        )
        print(f"Schema introspection result for '{tenant.name}': {schema}")
    except ConnectorError as exc:
        logger.warning(
            "Schema introspection failed for tenant %s (%s): %s",
            tenant.name,
            tenant.db_type,
            exc.message,
        )
    finally:
        connector.disconnect()

    return ConnectResponse(
        id=tenant.id,
        name=tenant.name,
        db_type=tenant.db_type,
        created_at=tenant.created_at,
        message="Database connected successfully",
    )


@router.post("/connections/{tenant_id}/test", response_model=TestConnectionResponse)
def test_connection(tenant_id: int, db: Session = Depends(get_db)) -> TestConnectionResponse:
    """Load a tenant, decrypt credentials, and test the stored connection."""
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id, Tenant.is_active.is_(True)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"Tenant {tenant_id} not found")

    try:
        connection_string = decrypt_string(tenant.encrypted_connection_string)
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    connector = _get_connector(tenant.db_type, connection_string)
    table_count: int | None = None

    try:
        connector.connect()
        success = connector.test_connection()
        if success:
            schema = connector.introspect_schema()
            table_count = len(schema.get("tables", []))
        return TestConnectionResponse(
            success=success,
            message="Connection successful" if success else "Connection test failed",
            db_type=tenant.db_type,
            table_count=table_count,
        )
    except ConnectorError as exc:
        return TestConnectionResponse(
            success=False,
            message=exc.message,
            db_type=tenant.db_type,
            table_count=None,
        )
    finally:
        connector.disconnect()
