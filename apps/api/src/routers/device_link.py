"""Sign a television in from a phone. The how and why are in
:mod:`src.services.auth.device_link`."""

import asyncio
import contextlib
import logging
from typing import Union

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.events.database import get_db_session
from src.db.users import APITokenUser, BackofficeAPITokenUser, PublicUser, UserRead
from src.routers.auth import get_token_expiry_ms
from src.security.auth import get_authenticated_user
from src.security.session_context import AMR_CLAIM, SORG_CLAIM, refuse_lms_session
from src.services.auth import device_link
from src.services.auth.device_link import (
    DeviceAnswer,
    DeviceApprove,
    DeviceGrant,
    DevicePoll,
    DevicePolled,
    DeviceRedeem,
    DeviceStart,
    DeviceStarted,
    DeviceWaiting,
)
from src.services.auth.session import track_login
from src.services.security.account_lockout import update_login_info
from src.services.security.rate_limiting import check_login_rate_limit, check_rate_limit, get_client_ip

logger = logging.getLogger(__name__)
router = APIRouter()

_WINDOW_SECONDS = 600


class DeviceSessionTokens(BaseModel):
    access_token: str
    refresh_token: str
    expiry: int | None = None


class DeviceSession(BaseModel):
    user: UserRead
    tokens: DeviceSessionTokens


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "code": "RATE_LIMITED",
            "message": "Too many attempts. Please try again in a few minutes.",
            "retry_after": retry_after,
        },
        headers={"Retry-After": str(retry_after)},
    )


def _count(key: str, most: int) -> tuple[bool, int, int]:
    # Without Redis the counter itself is a plain 500: say what is wrong first.
    device_link.store()
    return check_rate_limit(key, most, _WINDOW_SECONDS)


async def _limit(what: str, who: str, most: int) -> None:
    allowed, _seen, retry_after = await asyncio.to_thread(_count, f"device_link:{what}:{who}", most)
    if not allowed:
        raise _too_many(retry_after)


@router.post(
    "/start",
    response_model=DeviceStarted,
    summary="Show a sign-in code on a device",
    description=(
        "For a device that is hard to type on, such as a television. Returns a short code to show on "
        "its screen and a secret for asking whether a phone has answered."
    ),
    responses={429: {"description": "Too many codes asked for from this address"}},
)
async def api_device_start(request: Request, body: DeviceStart) -> DeviceStarted:
    # A school may have many screens behind one address.
    await _limit("start", get_client_ip(request), 120)
    return await asyncio.to_thread(device_link.start, body)


@router.get(
    "/{code}",
    response_model=DeviceWaiting,
    summary="Look up a device by the code on its screen",
    responses={404: {"description": "No device is showing this code"}},
)
async def api_device_look_up(request: Request, code: str) -> DeviceWaiting:
    await _limit("look", get_client_ip(request), 60)
    return await asyncio.to_thread(device_link.look_up, code)


@router.post(
    "/approve",
    response_model=DeviceGrant,
    summary="Let a device sign in as you",
    description=(
        "Returns a pass for the one device that made `challenge`. It works once, for a few minutes, "
        "and only together with the verifier that device keeps to itself."
    ),
    responses={401: {"description": "Not signed in"}, 403: {"description": "Not with an API token or a delegated session"}},
)
async def api_device_approve(
    body: DeviceApprove,
    current_user: Union[PublicUser, APITokenUser, BackofficeAPITokenUser] = Depends(get_authenticated_user),
) -> DeviceGrant:
    if not isinstance(current_user, PublicUser):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign in as a person to connect a device")
    refuse_lms_session()
    await _limit("approve", str(current_user.id), 30)
    return device_link.make_grant(current_user.user_uuid, body.challenge)


@router.post(
    "/token",
    response_model=DeviceSession,
    summary="Turn a pass into a session",
    description="Called by the device itself, on the server that made the pass. Sets no cookies.",
    responses={410: {"description": "The pass is invalid, expired or already used"}},
)
async def api_device_token(
    request: Request, body: DeviceRedeem, db_session: AsyncSession = Depends(get_db_session)
) -> DeviceSession:
    allowed, retry_after = await asyncio.to_thread(check_login_rate_limit, request)
    if not allowed:
        raise _too_many(retry_after)
    user, claims, access_token, refresh_token = await device_link.redeem_grant(db_session, body)
    session = DeviceSession(
        user=UserRead.model_validate(user),
        tokens=DeviceSessionTokens(
            access_token=access_token, refresh_token=refresh_token, expiry=get_token_expiry_ms()
        ),
    )
    await track_login(user.id, claims.get(AMR_CLAIM), claims.get(SORG_CLAIM))
    # The pass is spent by now, so bookkeeping must not cost them the sign-in.
    try:
        await update_login_info(user, get_client_ip(request), db_session)
    except Exception:
        logger.warning("Could not record last login", exc_info=True)
        with contextlib.suppress(Exception):
            await db_session.rollback()
    return session


@router.post(
    "/{code}/answer",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Hand a device its pass",
    description="Leaves the pass, and the server it is for, where the device will find it.",
    responses={404: {"description": "No device is showing this code"}, 409: {"description": "Already answered"}},
)
async def api_device_answer(request: Request, code: str, body: DeviceAnswer) -> None:
    await _limit("answer", get_client_ip(request), 60)
    await asyncio.to_thread(device_link.answer, code, body)


@router.post(
    "/{code}/poll",
    response_model=DevicePolled,
    summary="Ask whether a phone has answered",
    responses={404: {"description": "The code has expired: start again"}},
)
async def api_device_poll(code: str, body: DevicePoll) -> DevicePolled:
    found = await asyncio.to_thread(device_link.poll, code, body.secret)
    # By code, not by address: many screens can share one. Only a code that is
    # really on a screen is counted.
    await _limit("poll", device_link.tidy_code(code), 400)
    return found
