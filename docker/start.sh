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
pm2 start server-wrapper.js --cwd /app/web --name learnhouse-web > /dev/null 2>&1
# TanStack Start build of the web app; it serves /dash (see docker/nginx.conf).
# LEARNHOUSE_WEB_START=false sends those pages back to Next.js.
if [ "${LEARNHOUSE_WEB_START:-true}" = "false" ] || [ ! -f /app/web-start/server/index.mjs ]; then
    sed -i '/# BEGIN web-start/,/# END web-start/d' /etc/nginx/http.d/default.conf
else
    PORT=3100 HOST=127.0.0.1 pm2 start bun --cwd /app/web-start --name learnhouse-web-start -- server/index.mjs > /dev/null 2>&1
fi
pm2 start uv --cwd /app/api --name learnhouse-api -- run app.py
pm2 start node --cwd /app/collab --name learnhouse-collab -- dist/index.js

# Check if the services are running and log the status
pm2 status

# Start Nginx in the background
nginx -g 'daemon off;' &

# Tail PM2 logs with proper formatting
pm2 logs --raw
