#!/bin/sh

# Set environment variables for proper Python logging
export PYTHONUNBUFFERED=1
export PYTHONIOENCODING=utf-8

# Wait for database and redis if connection strings point to external services
# (In docker-compose, depends_on handles this, but useful for standalone)
if [ -n "$LEARNHOUSE_SQL_CONNECTION_STRING" ]; then
    DB_HOST=$(echo "$LEARNHOUSE_SQL_CONNECTION_STRING" | sed -n 's/.*@\([^:/]*\).*/\1/p')
    DB_PORT=$(echo "$LEARNHOUSE_SQL_CONNECTION_STRING" | sed -n 's/.*@[^:/]*:\([0-9]*\).*/\1/p')
    DB_PORT=${DB_PORT:-5432}
    if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ] && [ "$DB_HOST" != "127.0.0.1" ] && [ "$DB_HOST" != "db" ]; then
        echo "Waiting for external database at $DB_HOST:$DB_PORT..."
        timeout 30 sh -c 'until nc -z '"$DB_HOST"' '"$DB_PORT"'; do sleep 1; done' || true
    fi
fi

# The web app, API and collab server run as uid 1001, through run-as-learnhouse.
# This script and the nginx master stay root: nginx needs it to bind port 80,
# and its workers drop to the nginx user on their own.
APP_UID=$(run-as-learnhouse id -u)
if [ "$(id -u)" = 0 ] && [ "$APP_UID" = 1001 ]; then
    # Everything the apps write to. Images up to 2.0.1 ran as root, so files on
    # existing volumes can still belong to it. Only those are changed, which
    # keeps later starts fast.
    for path in /app/api/content /app/api/logs /app/api/data \
        /app/web/.next /app/web/public /app/web/runtime-config.json /home/learnhouse; do
        [ -e "$path" ] || continue
        if [ -n "$(find "$path" ! -user 1001 -print -quit 2> /dev/null)" ]; then
            echo "Giving the files in $path to the learnhouse user (uid 1001)..."
            # Keep the first errors, but let chown get through every file
            errors=$(find "$path" ! -user 1001 -exec chown -h 1001:1001 {} + 2>&1 | { head -n 3; cat > /dev/null; })
            [ -z "$errors" ] || printf 'WARNING: some files could not be changed:\n%s\n' "$errors"
        fi
        if ! run-as-learnhouse test -w "$path"; then
            echo "WARNING: LearnHouse cannot write to $path, so uploads and other changes there will fail."
            echo "WARNING: Give that folder to uid 1001 where it is stored (chown -R 1001:1001 <folder>),"
            echo "WARNING: or set LEARNHOUSE_RUN_AS_ROOT=true to keep running as root."
        fi
    done
elif [ "$APP_UID" = 0 ]; then
    echo "WARNING: LEARNHOUSE_RUN_AS_ROOT is set, so the web app, API and collab server run as root."
fi

# Start the services
# Use server-wrapper.js for runtime environment variable injection
# --kill-timeout is how long each one gets to finish when the container stops
run-as-learnhouse pm2 start server-wrapper.js --cwd /app/web --name learnhouse-web --kill-timeout 1500 > /dev/null 2>&1
run-as-learnhouse pm2 start /app/api/.venv/bin/python --interpreter none --cwd /app/api --name learnhouse-api --kill-timeout 1500 -- app.py
run-as-learnhouse pm2 start node --cwd /app/collab --name learnhouse-collab --kill-timeout 5000 -- dist/index.js

# Check if the services are running and log the status
run-as-learnhouse pm2 status

# Start Nginx in the background
nginx -g 'daemon off;' &

# Docker signals only this script, and kills the container 10 seconds later.
# Collaboration goes first: it saves open documents through the API.
stop_services() {
    trap '' TERM INT
    echo "Stopping LearnHouse..."
    run-as-learnhouse pm2 stop learnhouse-collab > /dev/null 2>&1
    run-as-learnhouse pm2 stop learnhouse-web learnhouse-api > /dev/null 2>&1
    nginx -s quit > /dev/null 2>&1
    exit 0
}
trap stop_services TERM INT

# Tail PM2 logs with proper formatting. In the background, because the shell
# only handles a signal while it waits.
run-as-learnhouse pm2 logs --raw &
wait $!
