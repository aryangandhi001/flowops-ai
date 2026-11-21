"""Password hashing and the password policy (standard library only).

Hashing uses **scrypt** (RFC 7914, ``hashlib.scrypt``): a memory-hard key-derivation function,
so each guess costs an attacker memory as well as CPU, which blunts GPU/ASIC cracking. The
parameters follow OWASP's Password Storage Cheat Sheet (N=2^17, r=8, p=1: 128 MiB per hash, about
0.1-0.3 s on a server core). The stored form carries its own parameters and salt:

    scrypt$<log2 N>$<r>$<p>$<salt, base64>$<hash, base64>

so the cost can be raised later. A hash stored with weaker parameters still verifies, and
``needs_rehash`` tells the login route to upgrade it.

``verify_password`` compares with ``hmac.compare_digest`` (constant time). For an unknown email or
an account without a password, the login route calls it with ``None``, which still runs one full
derivation, so response time does not reveal whether an account exists.
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from app.core.errors import ValidationFailedError

SCHEME = "scrypt"
LOG2_N = 17          # N = 131072
R = 8
P = 1
SALT_BYTES = 16
KEY_BYTES = 32
# hashlib refuses scrypt above its default 32 MiB memory cap; N=2^17, r=8 needs 128 MiB.
_MAXMEM = 256 * 1024 * 1024

MIN_LENGTH = 12
MAX_LENGTH = 128     # an upper bound stops a 1 MB "password" from being a denial-of-service
# A short list of the passwords that top every breach list; length rules out most of the rest.
_COMMON = frozenset({
    "password1234", "123456789012", "qwertyuiop12", "letmein12345", "welcome12345",
    "administrator", "changeme1234", "password123!", "iloveyou1234", "flowops12345",
    "admin1234567", "passwordpassword", "qwerty123456", "111111111111", "abcdefghijkl",
})


@dataclass(frozen=True)
class _Params:
    log2_n: int
    r: int
    p: int


def _derive(password: str, salt: bytes, params: _Params) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** params.log2_n,
                          r=params.r, p=params.p, maxmem=_MAXMEM, dklen=KEY_BYTES)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _current() -> _Params:
    # Read at call time, so tests can lower LOG2_N (monkeypatch) to keep the suite fast.
    return _Params(LOG2_N, R, P)


def hash_password(password: str) -> str:
    """Hash with a fresh random salt and the current parameters."""
    params = _current()
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, params)
    return f"{SCHEME}${params.log2_n}${params.r}${params.p}${_b64(salt)}${_b64(key)}"


def _parse(stored: str) -> tuple[_Params, bytes, bytes] | None:
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != SCHEME:
        return None
    try:
        params = _Params(int(parts[1]), int(parts[2]), int(parts[3]))
        salt, key = base64.b64decode(parts[4], validate=True), base64.b64decode(parts[5],
                                                                                validate=True)
    except ValueError:
        return None
    if not (10 <= params.log2_n <= 22 and 1 <= params.r <= 32 and 1 <= params.p <= 16):
        return None
    return params, salt, key


def verify_password(password: str, stored: str | None) -> bool:
    """True if ``password`` matches ``stored``. A missing or malformed hash never matches, but
    still costs one derivation, so every failure takes about the same time."""
    parsed = _parse(stored) if stored else None
    if parsed is None:
        _derive(password, b"\0" * SALT_BYTES, _current())
        return False
    params, salt, key = parsed
    if len(password) > MAX_LENGTH:
        return False
    return hmac.compare_digest(_derive(password, salt, params), key)


def needs_rehash(stored: str) -> bool:
    parsed = _parse(stored)
    return parsed is None or parsed[0] != _current()


def check_password_policy(password: str, *, email: str = "", display_name: str = "") -> None:
    """Raise ``ValidationFailedError`` with every reason the password is refused.

    Follows NIST SP 800-63B: a length minimum, no composition rules (they push people to
    predictable patterns like ``Password1!``), refuse known-common passwords and ones built from
    the account's own name or email.
    """
    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        problems.append(f"at most {MAX_LENGTH} characters")
    lowered = password.lower()
    if lowered in _COMMON or len(set(password)) < 4:
        problems.append("not a common or repetitive password")
    local = email.split("@", 1)[0].lower()
    if (len(local) >= 4 and local in lowered) or (
            display_name and len(display_name) >= 4 and display_name.lower() in lowered):
        problems.append("must not contain your email name or display name")
    if problems:
        raise ValidationFailedError("password refused: " + "; ".join(problems),
                                    extra={"errors": problems})
