from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Tuple
import asyncio
import hashlib
import hmac
import base64
import secrets
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from config.config import get_learnhouse_config


### 🔒 JWT ##############################################################

ACCESS_TOKEN_EXPIRE_MINUTES = 30
SECRET_KEY = get_learnhouse_config().security_config.auth_jwt_secret_key
ALGORITHM = "HS256"

### 🔒 JWT ##############################################################


### 🔒 Passwords Hashing ##############################################################


class Pbkdf2Sha256Hasher:
    """
    Custom hasher for legacy passlib pbkdf2_sha256 hashes.

    Passlib format: $pbkdf2-sha256$rounds$salt$checksum
    - salt and checksum are base64 encoded (using passlib's ab64 variant)

    This hasher only supports verification (for migration), not creating new hashes.
    """

    @classmethod
    def identify(cls, hash: str | bytes) -> bool:
        """Check if this is a passlib pbkdf2-sha256 hash."""
        if isinstance(hash, bytes):
            hash = hash.decode('utf-8')
        return hash.startswith('$pbkdf2-sha256$')

    def hash(self, password: str | bytes, salt: bytes | None = None) -> str:
        """
        Not implemented - we don't create new pbkdf2 hashes.
        All new hashes should use Argon2.
        """
        raise NotImplementedError("Pbkdf2Sha256Hasher is for verification only. Use Argon2 for new hashes.")

    def verify(self, password: str | bytes, hash: str | bytes) -> bool:
        """Verify a password against a passlib pbkdf2-sha256 hash."""
        if isinstance(hash, bytes):
            hash = hash.decode('utf-8')
        if isinstance(password, str):
            password = password.encode('utf-8')

        try:
            # Parse passlib format: $pbkdf2-sha256$rounds$salt$checksum
            parts = hash.split('$')
            if len(parts) != 5 or parts[1] != 'pbkdf2-sha256':
                return False

            rounds = int(parts[2])
            # Passlib uses a variant of base64 (ab64) - replace . with +
            salt_b64 = parts[3].replace('.', '+')
            checksum_b64 = parts[4].replace('.', '+')

            # Add padding if needed
            salt_b64 += '=' * (-len(salt_b64) % 4)
            checksum_b64 += '=' * (-len(checksum_b64) % 4)

            salt = base64.b64decode(salt_b64)
            expected_checksum = base64.b64decode(checksum_b64)

            # Compute the hash
            computed = hashlib.pbkdf2_hmac(
                'sha256',
                password,
                salt,
                rounds,
                dklen=len(expected_checksum)
            )

            # Constant-time comparison
            return secrets.compare_digest(computed, expected_checksum)

        except (ValueError, IndexError, base64.binascii.Error):
            return False

    def check_needs_rehash(self, hash: str | bytes) -> bool:
        """Always return True - we want to migrate away from pbkdf2."""
        return True


# Password hasher with migration support
# Primary: Argon2 (all new hashes)
# Legacy: pbkdf2_sha256 (verification only, will be migrated)
password_hash = PasswordHash((
    Argon2Hasher(),
    Pbkdf2Sha256Hasher(),
))


def security_hash_password(password: str) -> str:
    """
    Hash a password using Argon2.
    """
    return password_hash.hash(password)


def security_verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify a password against a hash using constant-time comparison.

    Supports multiple hash formats for backwards compatibility:
    - Argon2 (current)
    - pbkdf2_sha256 (legacy passlib format)
    """
    return password_hash.verify(plain_password, hashed_password)


def security_verify_and_update_password(plain_password: str, hashed_password: str) -> Tuple[bool, str | None]:
    """
    Verify a password and return a new hash if the current one uses a deprecated algorithm.

    This enables transparent migration from old hash formats (pbkdf2_sha256)
    to Argon2 without requiring users to reset their passwords.

    Args:
        plain_password: The plaintext password to verify
        hashed_password: The stored password hash

    Returns:
        Tuple of (is_valid, new_hash)
        - is_valid: True if password matches
        - new_hash: New Argon2 hash if migration needed, None otherwise
    """
    return password_hash.verify_and_update(plain_password, hashed_password)


### 🔒 Passwords Hashing ##############################################################


### 🔒 API token hashing ##############################################################


_TOKEN_PEPPER = SECRET_KEY.encode() if isinstance(SECRET_KEY, str) else bytes(SECRET_KEY)
_TOKEN_PEPPER_B64 = base64.b64encode(_TOKEN_PEPPER).decode("ascii")
_token_hasher = Argon2Hasher()


def _token_input(token: str) -> str:
    return f"{_TOKEN_PEPPER_B64}:{token}"


def _is_legacy_sha256_hash(stored_hash: str) -> bool:
    # Legacy hashes were pepperless SHA-256 hex digests: exactly 64 lowercase hex chars.
    if not isinstance(stored_hash, str) or len(stored_hash) != 64:
        return False
    try:
        int(stored_hash, 16)
    except ValueError:
        return False
    return stored_hash == stored_hash.lower()


def security_hash_token(token: str) -> str:
    return _token_hasher.hash(_token_input(token))


def security_verify_token(provided_token: str, stored_hash: str) -> bool:
    # Backwards compatibility: tokens created before the argon2id switch were
    # stored as pepperless SHA-256 hex. Detect that shape and verify directly
    # so existing customer tokens keep authenticating.
    if _is_legacy_sha256_hash(stored_hash):
        provided_hash = hashlib.sha256(provided_token.encode()).hexdigest()
        return secrets.compare_digest(provided_hash, stored_hash)
    try:
        return _token_hasher.verify(_token_input(provided_token), stored_hash)
    except Exception:
        return False


# Checking an Argon2 hash is slow on purpose (tens of milliseconds, 64 MB). A
# token is checked on every request, so a script making a hundred requests at
# once used to hold up everything else the process was serving. The slow check
# therefore runs off the event loop, and only the first time a process sees a
# token together with its stored hash.
#
# Only matches are remembered, as a keyed digest that means nothing outside
# this process. Callers still read the token's row on every request, so a
# revoked, expired or regenerated token stops working at once.
_VERIFIED_TOKENS_MAX = 2048
_verified_tokens: OrderedDict[bytes, None] = OrderedDict()
_verified_tokens_lock = Lock()
_verified_tokens_key = secrets.token_bytes(32)
# Two at a time: each check needs 64 MB while it runs.
_token_check_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="token-check")


def _verified_token_key(provided_token: str, stored_hash: str) -> bytes:
    message = f"{len(stored_hash)}:{stored_hash}{provided_token}"
    return hmac.new(_verified_tokens_key, message.encode(), hashlib.sha256).digest()


def _was_verified(key: bytes) -> bool:
    with _verified_tokens_lock:
        if key not in _verified_tokens:
            return False
        _verified_tokens.move_to_end(key)
        return True


def _verify_token_and_remember(provided_token: str, stored_hash: str, key: bytes) -> bool:
    # Requests that arrived together queue up here: the first one checks, the
    # others find its answer.
    if _was_verified(key):
        return True
    if not security_verify_token(provided_token, stored_hash):
        return False
    with _verified_tokens_lock:
        _verified_tokens[key] = None
        while len(_verified_tokens) > _VERIFIED_TOKENS_MAX:
            _verified_tokens.popitem(last=False)
    return True


async def security_verify_token_async(provided_token: str, stored_hash: str) -> bool:
    """``security_verify_token`` for request handlers: never blocks the event loop."""
    if _is_legacy_sha256_hash(stored_hash):
        return security_verify_token(provided_token, stored_hash)
    key = _verified_token_key(provided_token, stored_hash)
    if _was_verified(key):
        return True
    return await asyncio.get_running_loop().run_in_executor(
        _token_check_pool, _verify_token_and_remember, provided_token, stored_hash, key
    )


def security_token_needs_rehash(stored_hash: str) -> bool:
    """True when ``stored_hash`` uses a deprecated scheme that should be upgraded."""
    return _is_legacy_sha256_hash(stored_hash)


### 🔒 API token hashing ##############################################################
