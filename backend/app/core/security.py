"""Password hashing (Argon2id) and session-token helpers."""

import hashlib
import re
import secrets
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# argon2-cffi's defaults are Argon2id with RFC 9106 "low memory" parameters.
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


@lru_cache
def _dummy_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe(16))


def burn_password_check(password: str) -> None:
    """Spend the same time as a real check, so unknown accounts are not faster to reject."""
    verify_password(_dummy_hash(), password)


def new_session_token() -> str:
    """A 256-bit random token. Only its hash is ever stored in the database."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


_PHONE_STRIP = re.compile(r"[\s\-().]")


def normalize_phone(raw: str, default_country_code: str = "91") -> str | None:
    """Normalise to +<digits>. A bare 10-digit number gets the default country code.

    Returns None if the result is not 8-15 digits (E.164 length).
    """
    s = _PHONE_STRIP.sub("", raw.strip())
    if s.startswith("00"):
        s = "+" + s[2:]
    if s.startswith("+"):
        digits = s[1:]
    else:
        digits = s
        if len(digits) == 10:
            digits = default_country_code + digits
    if not digits.isdigit() or not 8 <= len(digits) <= 15:
        return None
    return "+" + digits


_INDIAN_MOBILE = re.compile(r"[6-9][0-9]{9}")  # ASCII digits only: 10 digits, the first one 6-9


def normalize_indian_mobile(raw: str) -> str | None:
    """Strict check for a NEW mobile number. Returns the canonical '+91XXXXXXXXXX' or None.

    Accepted: exactly 10 digits starting with 6-9, or '+91' followed by exactly 10 such digits.
    Spaces and hyphens are only separators and are ignored. Everything else is refused: other country
    codes, '91...' or '0...' without the plus sign, letters, other symbols, too few or too many digits.

    Used when numbers are ENTERED (sign-up, phone change, walk-in registration, admin-created accounts).
    Looking up an EXISTING number (login, password reset) still uses the lenient `normalize_phone`, so
    numbers that are already stored keep working.
    """
    s = re.sub(r"[ \-]", "", raw.strip())
    if s.startswith("+91"):
        s = s[3:]
    return "+91" + s if _INDIAN_MOBILE.fullmatch(s) else None


def normalize_email(raw: str) -> str:
    return raw.strip().lower()
