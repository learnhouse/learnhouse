"""Progress reports from long tools (bulk generation, many items).

A tool calls `report_progress(done, total, label)` as it goes. The caller
running the tool (Atlas) installs a reporter with `progress_reporter(fn)`
around the call to show a live "6 of 14" line; elsewhere (MCP, tests) it is
a no-op. Reporting never raises into the tool.

`report_live(data)` sends what is being made while it is made (a lesson's
text), for a caller that shows it.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
from typing import Any, Callable, Iterator

logger = logging.getLogger(__name__)

Reporter = Callable[[int, int, str | None], None]
_reporter: contextvars.ContextVar[Reporter | None] = contextvars.ContextVar("ai_tool_progress", default=None)
LiveReporter = Callable[[dict[str, Any]], None]
_live: contextvars.ContextVar[LiveReporter | None] = contextvars.ContextVar("ai_tool_live", default=None)


def report_progress(done: int, total: int, label: str | None = None) -> None:
    fn = _reporter.get()
    if fn is None:
        return
    try:
        fn(int(done), int(total), label)
    except Exception:
        logger.debug("progress reporter failed", exc_info=True)


def report_live(data: dict[str, Any]) -> None:
    fn = _live.get()
    if fn is None:
        return
    try:
        fn(data)
    except Exception:
        logger.debug("live reporter failed", exc_info=True)


@contextlib.contextmanager
def progress_reporter(fn: Reporter | None, live: LiveReporter | None = None) -> Iterator[None]:
    token, live_token = _reporter.set(fn), _live.set(live)
    try:
        yield
    finally:
        _reporter.reset(token)
        _live.reset(live_token)
