#!/bin/sh
set -e

# Create + seed the SQLite database only on first boot, so restarts keep data.
if [ ! -f elibrary.db ]; then
    python -m flask --app app init-db
    python -m flask --app app seed
else
    python -m flask --app app init-db
fi

exec gunicorn --bind "0.0.0.0:${PORT:-8000}" --workers 2 --access-logfile - app:app
