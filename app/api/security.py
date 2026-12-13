import hashlib
import hmac

from fastapi import HTTPException

from app.core.config import get_settings


def token_for(screening_id: str, purpose: str) -> str:
    secret = get_settings().secret_key
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="SECRET_KEY must be configured with at least 32 characters")
    message = f"hirex:{purpose}:{screening_id}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def require_token(screening_id: str, purpose: str, supplied: str | None) -> None:
    expected = token_for(screening_id, purpose)
    if not supplied or not hmac.compare_digest(expected, supplied):
        raise HTTPException(status_code=401, detail="Invalid provider authentication token")
