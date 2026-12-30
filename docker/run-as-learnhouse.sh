#!/bin/sh
# Run a command as the user that owns LearnHouse's files (uid and gid 1001)
# instead of root:
#
#   run-as-learnhouse pm2 status
#
# It runs as the current user when the container is not started as root, or when
# LEARNHOUSE_RUN_AS_ROOT asks to keep the old behaviour.
set -e

case "$(printf '%s' "$LEARNHOUSE_RUN_AS_ROOT" | tr '[:upper:]' '[:lower:]')" in
    true | 1 | yes | on) exec "$@" ;;
esac

[ "$(id -u)" = 0 ] || exec "$@"

exec su-exec 1001:1001 env HOME=/home/learnhouse PM2_HOME=/home/learnhouse/.pm2 "$@"
