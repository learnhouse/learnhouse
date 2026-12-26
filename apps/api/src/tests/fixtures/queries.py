"""Counting the SQL a piece of code sends."""

from contextlib import contextmanager

from sqlalchemy import event


@contextmanager
def _statements(db):
    """The statements sent through ``db`` while the block runs."""
    seen: list[str] = []

    def _record(conn, cursor, statement, *args):
        seen.append(" ".join(statement.split()))

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", _record)
