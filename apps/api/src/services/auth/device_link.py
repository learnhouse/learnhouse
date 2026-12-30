"""Sign a television in from a phone.

Typing an email and a password with a remote is slow, so a TV shows a QR code
(and the same code in letters) and a signed-in phone lets it in. Two servers
take part, and they are often the same one:

* the *meeting point*, where the TV waits and the phone leaves its answer. A TV
  that has not been told its school yet uses LearnHouse Cloud for this;
* the *school's server*, the one the phone is signed in to and the only one
  that ever hands out a session.

The TV keeps a random verifier to itself and publishes only its SHA-256
(``challenge``). The school's server signs a short-lived, single-use grant tied
to that challenge, and redeems it only together with the verifier. So neither
the code on the screen, nor the answer left at the meeting point, nor whoever
runs that meeting point can sign in as the person.

Waiting TVs live in Redis for ten minutes; nothing about them is kept after.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.redis import get_redis_client
from src.db.users import User
from src.security.auth import (
    _is_token_revoked_for_user,
    create_access_token,
    create_refresh_token,
    decode_jwt,
)
from src.security.session_context import carry_session_claims, get_session_provenance, session_claims
from src.services.auth.link_tokens import redeem_link_token

DEVICE_LINK_PURPOSE = "device_link"
CHALLENGE_CLAIM = "chl"
# How long a code on a screen stays good, and how often the TV asks about it.
CODE_TTL_SECONDS = 600
POLL_INTERVAL_SECONDS = 3
# The TV picks the grant up at its next question, so it needs very little time.
GRANT_TTL = timedelta(minutes=3)

# No 0/O, 1/I/L, or vowels: nothing to misread, and no words.
_ALPHABET = "BCDFGHJKMNPQRSTVWXZ23456789"
_CODE_LENGTH = 8
_NAME_LENGTH = 60
_NOT_CODE = re.compile(r"[^A-Z0-9]")
_DIGEST = r"^[A-Za-z0-9_-]{43}$"


class DeviceStart(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    challenge: str = Field(pattern=_DIGEST, description="Base64url SHA-256 of the verifier the device keeps to itself")
    name: str = Field(default="", max_length=_NAME_LENGTH, description="What the device calls itself, shown on the phone")
    kind: Literal["apple_tv", "android_tv", "other"] = "other"

    @field_validator("name", mode="before")
    @classmethod
    def _shorten(cls, value: Any) -> Any:
        # Apps count letters where we count code points, so theirs can still be
        # too long here. A long name must not keep a television from signing in.
        return value.strip()[:_NAME_LENGTH] if isinstance(value, str) else value


class DeviceStarted(BaseModel):
    code: str = Field(description="Show this on the screen, alone and inside the QR code")
    secret: str = Field(description="Lets this device, and no other, ask for the answer")
    expires_in: int
    interval: int = Field(description="Seconds to wait between two questions")


class DeviceWaiting(BaseModel):
    """What a phone needs to know about the device it is about to let in."""

    challenge: str
    name: str
    kind: str


class DeviceApprove(BaseModel):
    challenge: str = Field(pattern=_DIGEST)


class DeviceGrant(BaseModel):
    grant: str = Field(description="Single use, and only together with the device's verifier")


class DeviceAnswer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    server: str = Field(max_length=300, description="Address of the server that made the grant")
    grant: str = Field(min_length=1, max_length=2048)
    org: Optional[str] = Field(default=None, max_length=120, description="Slug of the organization to open")

    @field_validator("server")
    @classmethod
    def _web_address(cls, value: str) -> str:
        try:
            parts = urlsplit(value)
            valid = parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("server must be a web address")
        return value


class DevicePoll(BaseModel):
    secret: str = Field(min_length=1, max_length=100)


class DevicePolled(BaseModel):
    status: Literal["waiting", "ready"]
    server: Optional[str] = None
    grant: Optional[str] = None
    org: Optional[str] = None


class DeviceRedeem(BaseModel):
    grant: str = Field(min_length=1, max_length=2048)
    verifier: str = Field(min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


def _problem(code: int, name: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": name, "message": message})


def _gone() -> HTTPException:
    return _problem(
        status.HTTP_404_NOT_FOUND, "DEVICE_CODE_UNKNOWN", "This code has expired. Use the one on the screen now."
    )


def _grant_refused() -> HTTPException:
    return _problem(status.HTTP_410_GONE, "DEVICE_GRANT_INVALID", "This sign-in has expired. Please try again.")


def tidy_code(code: str) -> str:
    """A code as people type it (spaces, dashes, small letters) to its plain form."""
    return _NOT_CODE.sub("", code.upper()[:40])


def digest(value: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).rstrip(b"=").decode()


def store() -> Any:
    """Where waiting devices are kept, or a 503 when this server has no such place."""
    client = get_redis_client()
    if client is None:
        raise _problem(
            status.HTTP_503_SERVICE_UNAVAILABLE, "DEVICE_LINK_UNAVAILABLE", "Connecting a device is not available here."
        )
    return client


def _key(code: str) -> str:
    return f"device_link:{tidy_code(code)}"


def _answer_key(code: str) -> str:
    return f"{_key(code)}:answer"


def _read(client: Any, key: str) -> Optional[dict]:
    raw = client.get(key)
    return json.loads(raw) if raw else None


def _waiting(client: Any, code: str) -> dict:
    found = _read(client, _key(code))
    if found is None:
        raise _gone()
    return found


# These four talk to Redis with the blocking client: call them off the event loop.


def start(body: DeviceStart) -> DeviceStarted:
    client = store()
    secret = secrets.token_urlsafe(32)
    record = json.dumps(
        {"challenge": body.challenge, "name": body.name, "kind": body.kind, "secret": digest(secret)}
    )
    for _ in range(5):
        code = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))
        if client.set(_key(code), record, nx=True, ex=CODE_TTL_SECONDS):
            return DeviceStarted(
                code=code, secret=secret, expires_in=CODE_TTL_SECONDS, interval=POLL_INTERVAL_SECONDS
            )
    raise _problem(status.HTTP_503_SERVICE_UNAVAILABLE, "DEVICE_LINK_UNAVAILABLE", "Please try again in a moment.")


def look_up(code: str) -> DeviceWaiting:
    found = _waiting(store(), code)
    return DeviceWaiting(challenge=found["challenge"], name=found["name"], kind=found["kind"])


def answer(code: str, body: DeviceAnswer) -> None:
    client = store()
    _waiting(client, code)
    # Kept as long as the code, not the pass: a code connects one person, once.
    left = max(client.ttl(_key(code)), 1)
    if client.set(_answer_key(code), body.model_dump_json(), nx=True, ex=left):
        return
    # The first answer stands: another one could only take the screen away from
    # the person who just connected it, or tell a second phone it worked when
    # the television is long gone. The same one again is a phone that never
    # heard back.
    if (_read(client, _answer_key(code)) or {}).get("grant") != body.grant:
        raise _problem(status.HTTP_409_CONFLICT, "DEVICE_ALREADY_CONNECTED", "This device is already being connected.")


def poll(code: str, secret: str) -> DevicePolled:
    client = store()
    found = _waiting(client, code)
    if not hmac.compare_digest(found["secret"], digest(secret)):
        raise _gone()
    given = _read(client, _answer_key(code))
    return DevicePolled(status="ready", **given) if given else DevicePolled(status="waiting")


def make_grant(user_uuid: str, challenge: str) -> DeviceGrant:
    """Sign the pass for one device. It carries how the approving session was
    signed in, so the organization's sign-in rules hold on the TV as well, and
    no name or email: it travels through the meeting point."""
    provenance = get_session_provenance()
    claims = (
        session_claims(
            provenance.amr, provenance.org_id, provenance.legacy_grace_expires, provenance.custom_domain
        )
        if provenance
        else {}
    )
    return DeviceGrant(
        grant=create_access_token(
            data={
                "sub": user_uuid,
                "purpose": DEVICE_LINK_PURPOSE,
                "jti": secrets.token_urlsafe(16),
                CHALLENGE_CLAIM: challenge,
                **claims,
            },
            expires_delta=GRANT_TTL,
        )
    )


async def redeem_grant(db_session: AsyncSession, body: DeviceRedeem) -> tuple[User, dict, str, str]:
    """Spend a grant. Returns the person, the session's provenance claims and
    its access and refresh tokens."""
    payload = decode_jwt(body.grant) or {}
    jti, exp = payload.get("jti"), payload.get("exp")
    if (
        payload.get("purpose") != DEVICE_LINK_PURPOSE
        or payload.get("type") != "access"
        or not jti
        or not isinstance(exp, int)
        or not hmac.compare_digest(str(payload.get(CHALLENGE_CLAIM)), digest(body.verifier))
    ):
        raise _grant_refused()
    if not await redeem_link_token(db_session, jti, DEVICE_LINK_PURPOSE, exp):
        raise _grant_refused()

    user = (await db_session.execute(select(User).where(User.user_uuid == str(payload.get("sub"))))).scalars().first()
    # Signed out or password changed since the phone said yes: so is the TV.
    if user is None or not user.id or _stale(user, payload):
        raise _grant_refused()

    claims = carry_session_claims(payload)
    # The second factor, if there is one, was given on the approving session.
    data = {"sub": user.email, "purpose": "session", **claims}
    return user, claims, create_access_token(data=data), create_refresh_token(data=data)


def _stale(user: User, payload: dict) -> bool:
    issued = datetime.fromtimestamp(payload.get("iat") or 0, tz=timezone.utc)
    changed = user.password_changed_at
    if isinstance(changed, datetime):
        if changed.tzinfo is None:
            changed = changed.replace(tzinfo=timezone.utc)
        if issued < changed:
            return True
    return _is_token_revoked_for_user(user.id or 0, issued)
