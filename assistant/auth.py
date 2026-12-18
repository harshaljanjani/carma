import hashlib
import hmac
import logging
import os
import secrets
import time
import uuid
from dataclasses import dataclass

import jwt

log = logging.getLogger(__name__)

TOKEN_TTL_S = int(os.getenv("TOKEN_TTL_S", str(12 * 3600)))
MIN_PASSCODE = 8
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def _load_secret():
    secret = os.getenv("CARMA_SECRET")
    if secret:
        if len(secret) < 32:
            raise RuntimeError("CARMA_SECRET must be at least 32 characters")
        return secret
    log.warning("CARMA_SECRET is not set: using a temporary key, so sign-ins end when this process does")
    return secrets.token_urlsafe(48)


_SECRET = _load_secret()


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class Identity:
    user_id: str
    guest: bool = True


def new_guest():
    return Identity(f"guest-{uuid.uuid4()}", guest=True)


def issue_token(identity, now=None):
    now = int(now or time.time())
    claims = {"sub": identity.user_id, "guest": identity.guest, "iat": now, "exp": now + TOKEN_TTL_S}
    return jwt.encode(claims, _SECRET, algorithm="HS256")


def read_token(token):
    try:
        claims = jwt.decode(
            token, _SECRET, algorithms=["HS256"], options={"require": ["sub", "exp"]}
        )
    except jwt.PyJWTError as exc:
        raise AuthError("sign in again") from exc
    return Identity(claims["sub"], guest=bool(claims.get("guest", True)))


def hash_passcode(passcode):
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(passcode.encode(), salt=salt, **_SCRYPT).hex()}"


_NO_ACCOUNT = hash_passcode(secrets.token_hex(16))


def check_passcode(passcode, stored):
    salt, expected = (stored or _NO_ACCOUNT).split("$")
    actual = hashlib.scrypt(passcode.encode(), salt=bytes.fromhex(salt), **_SCRYPT)
    return hmac.compare_digest(actual.hex(), expected) and stored is not None


def is_staff(key):
    expected = os.getenv("CARMA_STAFF_KEY")
    return bool(expected and key) and hmac.compare_digest(key, expected)
