"""Checks for one block attribute: a value in, what is wrong with it (or None)
out. Shared by the page schema (doc_ops) and by blocks registered from outside
it (content_nodes), so keep this module free of other imports."""

from __future__ import annotations

import re
from typing import Any, Callable

_URL = re.compile(r"^https?://[^\s<>\"']{1,2040}$", re.I)


def is_web_url(value: Any) -> bool:
    return isinstance(value, str) and bool(_URL.match(value))


def text(limit: int, *, null: bool = True, empty: bool = True) -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if v is None:
            return None if null else "must be text"
        if not isinstance(v, str):
            return "must be text"
        if len(v) > limit:
            return f"must be at most {limit} characters"
        if not empty and not v.strip():
            return "must not be empty"
        return None

    return check


def whole(lo: int, hi: int, *, null: bool = False) -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if v is None and null:
            return None
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            return f"must be a whole number from {lo} to {hi}"
        return None

    return check


def one_of(*values: Any) -> Callable[[Any], str | None]:
    return lambda v: None if v in values else f"must be one of {', '.join(map(repr, values))}"


def boolean(v: Any) -> str | None:
    return None if isinstance(v, bool) else "must be true or false"


def url(*, null: bool = True, empty: bool = False) -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if v is None and null:
            return None
        if v == "" and empty:
            return None
        return None if is_web_url(v) else "must be an http(s) URL"

    return check
