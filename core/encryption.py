from cryptography.fernet import Fernet, InvalidToken

from core.config import settings
from core.exceptions import EncryptionError

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    """Return a cached Fernet instance, raising if FERNET_KEY is missing."""
    global _fernet
    if _fernet is not None:
        return _fernet

    key = settings.FERNET_KEY
    if not key or key == "your-fernet-key-here":
        raise EncryptionError(
            "FERNET_KEY is missing or invalid. "
            "Set FERNET_KEY in your .env file. "
            'Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )

    try:
        _fernet = Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:
        raise EncryptionError(
            "FERNET_KEY is not a valid Fernet key. "
            'Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        ) from exc

    return _fernet


def encrypt_string(plaintext: str) -> str:
    """Encrypt a plaintext string and return the ciphertext as a UTF-8 string."""
    fernet = _get_fernet()
    try:
        return fernet.encrypt(plaintext.encode()).decode()
    except Exception as exc:
        raise EncryptionError(f"Failed to encrypt data: {exc}") from exc


def decrypt_string(ciphertext: str) -> str:
    """Decrypt a ciphertext string and return the original plaintext."""
    fernet = _get_fernet()
    try:
        return fernet.decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise EncryptionError("Failed to decrypt data: invalid token or key") from exc
    except Exception as exc:
        raise EncryptionError(f"Failed to decrypt data: {exc}") from exc
