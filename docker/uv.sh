#!/bin/sh
# `docker exec` opens a root shell, and `uv run` is how the CLI and the docs run
# migrations and maintenance commands there. Drop to the app's user first, so
# those commands never leave files behind that the app cannot change.
# Everything else (uv pip, uv sync, ...) still runs as whoever called it.
if [ "$1" = run ]; then
    exec run-as-learnhouse /bin/uv "$@"
fi
exec /bin/uv "$@"
