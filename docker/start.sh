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

# Start the services
# Use server-wrapper.js for runtime environment variable injection
# --kill-timeout is how long each one gets to finish when the container stops
pm2 start server-wrapper.js --cwd /app/web --name learnhouse-web --kill-timeout 1500 > /dev/null 2>&1
pm2 start uv --cwd /app/api --name learnhouse-api --kill-timeout 1500 -- run app.py
pm2 start node --cwd /app/collab --name learnhouse-collab --kill-timeout 5000 -- dist/index.js

# Check if the services are running and log the status
pm2 status

# Start Nginx in the background
nginx -g 'daemon off;' &

# Docker signals only this script, and kills the container 10 seconds later.
# Collaboration goes first: it saves open documents through the API.
stop_services() {
    trap '' TERM INT
    echo "Stopping LearnHouse..."
    pm2 stop learnhouse-collab > /dev/null 2>&1
    pm2 stop learnhouse-web learnhouse-api > /dev/null 2>&1
    nginx -s quit > /dev/null 2>&1
    exit 0
}
trap stop_services TERM INT

# Tail PM2 logs with proper formatting. In the background, because the shell
# only handles a signal while it waits.
pm2 logs --raw &
wait $!
