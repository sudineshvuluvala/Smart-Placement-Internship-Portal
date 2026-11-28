import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app


def _get_fernet() -> Fernet:
    """Build a Fernet instance from PERSONAL_KEY_ENCRYPTION_SECRET."""
    secret = (current_app.config.get("PERSONAL_KEY_ENCRYPTION_SECRET") or "").strip()
    if not secret:
        secret = current_app.config["SECRET_KEY"]
    try:
        # Use directly if already a valid 32-byte urlsafe base64 Fernet key
        return Fernet(secret.encode("utf-8"))
    except Exception:
        derived = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
        return Fernet(derived)


def encrypt_api_key(raw_key: str) -> str:
    """Encrypt a personal API key for at-rest storage."""
    return _get_fernet().encrypt(raw_key.encode("utf-8")).decode("utf-8")


def decrypt_api_key(token: str) -> str | None:
    """Decrypt a stored personal API key, returning None on invalid/corrupt token."""
    if not token:
        return None
    try:
        return _get_fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def mask_api_key(raw_key: str | None) -> str:
    """Return a masked representation (never exposing the full key)."""
    if not raw_key or len(raw_key) < 8:
        return "••••••••" if raw_key else ""
    return f"{raw_key[:4]}••••••••{raw_key[-4:]}"
