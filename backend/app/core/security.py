import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import pyotp
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

# OWASP-recommended Argon2id parameters
_ph = PasswordHasher(
    time_cost=3,
    memory_cost=65536,  # 64 MiB
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def hash_password(plain_password: str) -> str:
    return _ph.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


def generate_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_csrf_token(session_token_hash: str) -> str:
    settings = get_settings()
    nonce = secrets.token_hex(16)
    mac = hmac.new(
        settings.csrf_secret.encode("utf-8"),
        f"{session_token_hash}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{nonce}.{mac}"


def verify_csrf_token(csrf_token: Optional[str], session_token_hash: str) -> bool:
    if not csrf_token or "." not in csrf_token:
        return False
    settings = get_settings()
    nonce, provided_mac = csrf_token.split(".", 1)
    expected_mac = hmac.new(
        settings.csrf_secret.encode("utf-8"),
        f"{session_token_hash}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(provided_mac, expected_mac)


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def get_totp_provisioning_uri(email: str, secret: str) -> str:
    settings = get_settings()
    return pyotp.totp.TOTP(secret).provisioning_uri(
        name=email, issuer_name=f"{settings.organization_name} Connect"
    )


def verify_totp_code(secret: str, code: str) -> bool:
    if not secret or not code:
        return False
    cleaned = code.strip().replace(" ", "")
    return pyotp.TOTP(secret).verify(cleaned, valid_window=1)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def session_expiry() -> datetime:
    settings = get_settings()
    return utc_now() + timedelta(hours=settings.session_ttl_hours)
