"""Organization addresses: a good default from the name, and whether it's free.

The address is the org's subdomain, so a new admin should never have to invent
one: we derive it from the name and, when that's taken, offer the nearest free
variant instead of a red error.
"""

import re
import secrets
import unicodedata
from typing import Optional

from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.organizations import Organization
from src.services.email.utils import ORG_SLUG_LABEL

MAX_SLUG_LENGTH = 40

# Hostnames the platform itself answers on, or that would read as the
# platform's own pages. Checked here and refused by the onboarding create
# endpoint (the older POST /orgs/ keeps its own rules).
RESERVED_SLUGS = frozenset({
    "admin", "api", "app", "apps", "auth", "billing", "blog", "cdn", "cname",
    "dashboard", "dev", "docs", "help", "home", "learnhouse", "login", "mail",
    "media", "new", "oauth", "signup", "static", "status", "support", "www",
})


def slugify(value: str) -> str:
    """Lower-case ASCII, words joined by single dashes, at most MAX_SLUG_LENGTH."""
    text = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:MAX_SLUG_LENGTH].strip("-")


def slug_problem(slug: str) -> Optional[str]:
    """Why a slug can't be used regardless of who holds it, or None."""
    if not slug or len(slug) > MAX_SLUG_LENGTH or not ORG_SLUG_LABEL.fullmatch(slug):
        return "invalid"
    if slug in RESERVED_SLUGS:
        return "reserved"
    return None


async def is_taken(slug: str, db_session: AsyncSession, *, org_id: Optional[int] = None) -> bool:
    """Held by an organization (other than ``org_id``). Case-insensitive.
    Where former addresses are kept (Enterprise Edition), one of another
    org's old addresses is taken too: it still redirects to that org."""
    from src.core.ee_hooks import get_ee_module

    wanted = (slug or "").lower()
    current = select(Organization.id).where(func.lower(Organization.slug) == wanted)
    if org_id is not None:
        current = current.where(Organization.id != org_id)
    if (await db_session.execute(current.limit(1))).first() is not None:
        return True
    history = get_ee_module("ee.services.org_address")
    return history is not None and await history.held_by_another(wanted, db_session, org_id=org_id)


async def suggest_slug(base: str, db_session: AsyncSession) -> str:
    """The first free address close to ``base``: base, base-2 … base-9, then a random tail."""
    root = slugify(base) or "academy"
    if slug_problem(root) == "reserved":
        root = f"{root}-academy"
    candidates = [root] + [f"{root[:MAX_SLUG_LENGTH - 2]}-{n}" for n in range(2, 10)]
    for candidate in candidates:
        if slug_problem(candidate) is None and not await is_taken(candidate, db_session):
            return candidate
    while True:
        candidate = f"{root[:MAX_SLUG_LENGTH - 5]}-{secrets.token_hex(2)}"
        if not await is_taken(candidate, db_session):
            return candidate


async def check_slug(name: str, slug: Optional[str], db_session: AsyncSession) -> dict:
    """Availability of ``slug`` (or the default derived from ``name``) and a free alternative."""
    wanted = (slug or "").strip().lower() if slug else slugify(name)
    problem = slug_problem(wanted)
    if problem is None and await is_taken(wanted, db_session):
        problem = "taken"
    suggestion = wanted if problem is None else await suggest_slug(wanted or name, db_session)
    return {"slug": wanted, "available": problem is None, "reason": problem, "suggestion": suggestion}
