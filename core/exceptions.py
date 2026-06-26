"""Custom exception classes for QueryMind."""


class ConnectorError(Exception):
    """DB connection or query error."""

    def __init__(self, message: str, original_error: Exception | None = None):
        self.message = message
        self.original_error = original_error
        super().__init__(message)


class TenantNotFoundError(Exception):
    """Raised when a tenant cannot be found by id."""


class EncryptionError(Exception):
    """Raised when encryption or decryption fails."""


class ValidationError(Exception):
    """Raised when input validation fails."""
