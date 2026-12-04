#!/bin/bash
# Run by cPanel "Deploy HEAD Commit" (see /.cpanel.yml).
# Installs packages, updates the database and static files, restarts the app.
set -e
cd "$(dirname "$0")"

# Virtualenv created by cPanel "Setup Python App" for this folder
ACTIVATE=$(find "$HOME/virtualenv" -path "*pharmacy_mgmt/*/bin/activate" 2>/dev/null | head -1)
if [ -z "$ACTIVATE" ]; then
    echo "No Python app found. Create it in Setup Python App first." >&2
    exit 1
fi
source "$ACTIVATE"

pip install -q -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput

# Tell Passenger to reload the app
mkdir -p tmp
touch tmp/restart.txt
