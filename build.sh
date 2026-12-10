#!/usr/bin/env bash
# Render.com build script — runs on every deploy.
set -o errexit
set -o pipefail
set -o nounset

echo "→ Installing Python dependencies"
pip install --upgrade pip
pip install -r requirements.txt

echo "→ Collecting static files"
python manage.py collectstatic --noinput

echo "→ Applying migrations"
python manage.py migrate --noinput

echo "→ Seeding SMS templates (idempotent)"
python manage.py seed_sms_templates || true

echo "✓ Build complete"
