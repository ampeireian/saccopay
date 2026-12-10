#!/usr/bin/env bash
# =============================================================================
# SaccoPay — Fly.io deployment setup script
# Creates every file needed for `flyctl deploy` to succeed.
# Backs up any file it overwrites with .bak extension.
# Run from the project root: bash deploy-fly.sh
# =============================================================================
set -o errexit
set -o pipefail
set -o nounset

# Resolve the script's own directory so relative paths work no matter where
# it's invoked from.
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

BACKUP_SUFFIX=".bak.$(date +%Y%m%d_%H%M%S)"

say() { printf "%b\n" "${BLUE}▶${NC} $*"; }
ok()  { printf "%b\n" "${GREEN}✓${NC} $*"; }
warn(){ printf "%b\n" "${YELLOW}⚠${NC} $*"; }
err() { printf "%b\n" "${RED}✗${NC} $*"; }

backup_if_exists() {
    local f="$1"
    if [ -f "$f" ]; then
        cp "$f" "${f}${BACKUP_SUFFIX}"
        warn "Backed up existing $f → ${f}${BACKUP_SUFFIX}"
    fi
}

write_file() {
    local path="$1"
    local content="$2"
    mkdir -p "$(dirname "$path")"
    backup_if_exists "$path"
    printf '%s' "$content" > "$path"
    ok "Wrote $path"
}

# =============================================================================
# 0. Sanity: must be at the project root
# =============================================================================
if [ ! -f "manage.py" ]; then
    err "manage.py not found. Run this from the SaccoPay project root."
    err "Current directory: $PWD"
    exit 1
fi

ok "Project root: $PWD"

# =============================================================================
# 1. Dockerfile
# =============================================================================
say "Creating Dockerfile"
write_file "Dockerfile" 'FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# OS libs: psycopg needs libpq, reportlab needs freetype
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev libfreetype6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . /app/

# Collect static at build time so WhiteNoise has the manifest ready.
# A placeholder key lets collectstatic run without real secrets.
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput || true

EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "2", "--threads", "4", "--timeout", "60", \
     "--access-logfile", "-", "--error-logfile", "-"]
'

# =============================================================================
# 2. .dockerignore
# =============================================================================
say "Creating .dockerignore"
write_file ".dockerignore" '.venv/
venv/
__pycache__/
*.pyc
*.pyo
db.sqlite3
staticfiles/
media/
.env
.env.*
!.env.example
.git/
.gitignore
node_modules/
mobile_app/
.render/
README.md
deploy-fly.sh
'

# =============================================================================
# 3. fly.toml
# =============================================================================
say "Creating fly.toml"
write_file "fly.toml" '# SaccoPay — Fly.io configuration
# Replace `saccopay-nancy` with your actual app name if different.
# After the first deploy, do NOT change `app` — it must match the deployed app.
app = "saccopay-nancy"
primary_region = "jnb"

[build]
  dockerfile = "Dockerfile"

[env]
  PORT = "8000"
  DJANGO_SETTINGS_MODULE = "config.settings"
  DJANGO_DEBUG = "0"
  PYTHONUNBUFFERED = "1"

[http_service]
  internal_port = 8000
  force_https = true
  auto_stop_machines = false
  auto_start_machines = true
  min_machines_running = 1
  processes = ["app"]

[[http_service.checks]]
  interval = "30s"
  timeout = "5s"
  grace_period = "10s"
  method = "GET"
  path = "/api/v1/health/"

[[vm]]
  size = "shared-cpu-1x"
  memory = "512mb"
'

# =============================================================================
# 4. requirements.txt — verify or extend
# =============================================================================
say "Verifying requirements.txt"
if [ ! -f requirements.txt ]; then
    write_file "requirements.txt" 'Django>=5.2,<5.3
djangorestframework>=3.15,<3.16
djangorestframework-simplejwt>=5.3,<6.0
django-cors-headers>=4.4,<5.0
dj-database-url>=2.2,<3.0
whitenoise>=6.7,<7.0
python-dotenv>=1.0,<2.0
psycopg[binary]>=3.2,<4.0
reportlab>=4.2,<5.0
gunicorn>=23.0,<24.0
'
else
    # Ensure gunicorn and psycopg are present
    for pkg in "gunicorn" "psycopg" "whitenoise" "dj-database-url"; do
        if ! grep -qi "$pkg" requirements.txt; then
            echo "$pkg" >> requirements.txt
            ok "Added $pkg to requirements.txt"
        fi
    done
    ok "requirements.txt verified"
fi

# =============================================================================
# 5. build.sh (Render entry, also useful)
# =============================================================================
say "Creating build.sh"
write_file "build.sh" '#!/usr/bin/env bash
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
'
chmod +x build.sh 2>/dev/null || true

# =============================================================================
# 6. run_daily_crons management command
# =============================================================================
say "Creating sms/management/commands/run_daily_crons.py"
write_file "sms/management/commands/run_daily_crons.py" '"""
Run every daily cron job in one process.

Designed for Fly.io and Render free/starter tiers where running three
independent scheduled processes is overkill. Each sub-command dedupes
internally, so running this every day is safe.

Usage:
    python manage.py run_daily_crons
"""
from __future__ import annotations

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Run all daily crons in one process."

    def handle(self, *args, **opts):
        today = timezone.localdate()
        self.stdout.write(f"▶ Running daily crons for {today.isoformat()}")

        # 1. Loan reminders — every day
        try:
            self.stdout.write("\n→ send_loan_reminders")
            call_command("send_loan_reminders")
        except Exception as exc:
            self.stderr.write(f"send_loan_reminders failed: {exc}")

        # 2. License warnings — every day (command dedupes internally)
        try:
            self.stdout.write("\n→ send_license_warnings")
            call_command("send_license_warnings")
        except Exception as exc:
            self.stderr.write(f"send_license_warnings failed: {exc}")

        # 3. Monthly summaries — only on the 1st
        if today.day == 1:
            try:
                self.stdout.write("\n→ send_monthly_summaries")
                call_command("send_monthly_summaries")
            except Exception as exc:
                self.stderr.write(f"send_monthly_summaries failed: {exc}")
        else:
            self.stdout.write("\n→ send_monthly_summaries: skipped (not the 1st)")

        self.stdout.write(f"\n✓ Daily crons complete")
'

# =============================================================================
# 7. Cron HTTP endpoint (saccos/views_cron.py)
# =============================================================================
say "Creating saccos/views_cron.py"
write_file "saccos/views_cron.py" '"""HTTP-triggerable cron endpoints for external schedulers."""
from __future__ import annotations

import os

from django.core.management import call_command
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST


def _authorized(request) -> bool:
    """Require a shared secret via X-Cron-Token header or ?token= query param."""
    expected = os.environ.get("CRON_SECRET", "")
    if not expected:
        return False
    provided = (
        request.headers.get("X-Cron-Token")
        or request.GET.get("token", "")
    )
    return provided == expected


@csrf_exempt
@require_POST
def run_daily_crons(request):
    """
    POST /cron/run-daily/
    Runs all three daily commands. Called by cron-job.org or similar.
    """
    if not _authorized(request):
        return JsonResponse({"detail": "Unauthorized"}, status=401)

    from io import StringIO
    buf = StringIO()
    results = {}

    for name in ("send_loan_reminders", "send_license_warnings"):
        try:
            call_command(name, stdout=buf, stderr=buf)
            results[name] = "ok"
        except Exception as exc:
            results[name] = f"error: {exc}"

    from django.utils import timezone
    if timezone.localdate().day == 1:
        try:
            call_command("send_monthly_summaries", stdout=buf, stderr=buf)
            results["send_monthly_summaries"] = "ok"
        except Exception as exc:
            results["send_monthly_summaries"] = f"error: {exc}"
    else:
        results["send_monthly_summaries"] = "skipped (not the 1st)"

    return JsonResponse({
        "status": "ok",
        "results": results,
        "log": buf.getvalue()[-2000:],
    })
'

# =============================================================================
# 8. Ensure config/urls.py has the cron route
# =============================================================================
say "Verifying config/urls.py has cron route"
if ! grep -q "views_cron" config/urls.py 2>/dev/null; then
    # Append the cron route to the URL file
    {
        echo ""
        echo "# Cron endpoints for external schedulers"
        echo "from saccos.views_cron import run_daily_crons"
        echo "urlpatterns += ["
        echo "    path(\"cron/run-daily/\", run_daily_crons, name=\"cron_run_daily\"),"
        echo "]"
    } >> config/urls.py
    ok "Appended cron route to config/urls.py"
else
    ok "config/urls.py already has the cron route"
fi

# =============================================================================
# 9. Health check with DB probe
# =============================================================================
say "Verifying health_view supports ?db=1"
if ! grep -q 'request.GET.get("db")' saccos/views.py 2>/dev/null; then
    warn "health_view does not support ?db=1 — leaving as-is"
    warn "If you need DB health checks, edit saccos/views.py manually"
else
    ok "health_view already supports ?db=1"
fi

# =============================================================================
# 10. .env.example
# =============================================================================
say "Verifying .env.example"
if [ ! -f .env.example ]; then
    write_file ".env.example" '09b30ae2f0b0295bfd21ba2abfd033a3f3429b12f02d39d2ffebac3a41fc79e6
DJANGO_DEBUG=1
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:8000

# Neon: paste from neon.tech, change postgresql:// → postgres://
DATABASE_URL=
DB_SSL_REQUIRE=0

SACCOPAY_PLATFORM_PHONE=+256778212576
SACCOPAY_PUBLIC_URL=http://localhost:8000

YOOLA_API_KEY=
YOOLA_API_BASE=https://yoolasms.com/api/v1
YOOLA_SENDER_ID=
SMS_ENABLED=1
SMS_DAILY_LIMIT_PER_PHONE=3

PIN_MAX_FAILED_ATTEMPTS=5
PIN_LOCKOUT_MINUTES=15
LICENSE_GRACE_DAYS=30

CORS_ALLOWED_ORIGINS=capacitor://localhost,http://localhost

CRON_SECRET=83885e63678f57f228b77a4ca439bb6ec43969f14d4986b70261d7113c313d1d
'
else
    ok ".env.example exists"
fi

# =============================================================================
# 11. .gitignore — verify essentials
# =============================================================================
say "Verifying .gitignore"
if [ ! -f .gitignore ]; then
    write_file ".gitignore" '__pycache__/
*.py[cod]
.venv/
venv/
env/
db.sqlite3
/staticfiles/
/media/
.env
.env.*
!.env.example
.vscode/
.idea/
*.swp
.DS_Store
mobile_app/node_modules/
mobile_app/android/
mobile_app/ios/
mobile_app/dist/
.render/
'
else
    for entry in ".env" "db.sqlite3" "staticfiles" "__pycache__" ".venv"; do
        if ! grep -q "^$entry" .gitignore 2>/dev/null && ! grep -q "^/$entry" .gitignore 2>/dev/null; then
            echo "$entry" >> .gitignore
            ok "Added $entry to .gitignore"
        fi
    done
    ok ".gitignore verified"
fi

# =============================================================================
# Summary + next-step checklist
# =============================================================================
echo ""
echo "════════════════════════════════════════════════════════════════════════════════"
ok "Deployment files are in place"
echo "════════════════════════════════════════════════════════════════════════════════"
echo ""
echo "Files now present:"
for f in Dockerfile .dockerignore fly.toml requirements.txt build.sh .env.example .gitignore \
         sms/management/commands/run_daily_crons.py saccos/views_cron.py; do
    if [ -f "$f" ]; then
        printf "  ${GREEN}✓${NC} %s\n" "$f"
    else
        printf "  ${RED}✗${NC} %s (missing)\n" "$f"
    fi
done
echo ""
echo "════════════════════════════════════════════════════════════════════════════════"
echo ""
echo "NEXT STEPS (run in this order):"
echo ""
echo "1. Commit everything to git:"
echo "     git add ."
echo "     git commit -m \"Add Fly.io deployment files\""
echo "     git push"
echo ""
echo "2. Generate the two hex secrets (run twice, save both):"
echo "     openssl rand -hex 32"
echo ""
echo "3. Fix DNS if you haven't already (the earlier api.fly.io error):"
echo "     nslookup api.fly.io"
echo "     # if it fails, set DNS to 1.1.1.1 and 8.8.8.8 via Control Panel →"
echo "     # Network → ncpa.cpl, then: ipconfig /flushdns"
echo ""
echo "4. Get your Neon password (if lost, reset at neon.tech → Roles):"
echo "     https://console.neon.tech → your project → Settings → Roles"
echo ""
echo "5. Sign up for Fly (uses full path if PATH not set):"
echo "     C:\\Users\\NANCY10\\.fly\\bin\\flyctl.exe auth signup"
echo ""
echo "6. Launch (creates the app, doesn't deploy yet):"
echo "     C:\\Users\\NANCY10\\.fly\\bin\\flyctl.exe launch --no-deploy"
echo "     # app name: press Enter for saccopay-nancy"
echo "     # region: jnb (Johannesburg)"
echo "     # Postgres: No    Redis: No    Deploy: No"
echo ""
echo "7. Set secrets (single line, replace placeholders):"
echo "     C:\\Users\\NANCY10\\.fly\\bin\\flyctl.exe secrets set \\"
echo "         DJANGO_SECRET_KEY=\"HEX1\" CRON_SECRET=\"HEX2\" \\"
echo "         DATABASE_URL=\"postgres://neondb_owner:npg_lczW8Ju1synv@ep-falling-fire...neon.tech/neondb?sslmode=require\" \\"
echo "         DJANGO_ALLOWED_HOSTS=\"saccopay-nancy.fly.dev,.fly.dev\" \\"
echo "         DJANGO_CSRF_TRUSTED_ORIGINS=\"https://saccopay-nancy.fly.dev\" \\"
echo "         YOOLA_API_KEY=\"YOUR_YOOLA_KEY\" \\"
echo "         YOOLA_API_BASE=\"https://yoolasms.com/api/v1\" \\"
echo "         SACCOPAY_PLATFORM_PHONE=\"+256778212576\" \\"
echo "         SACCOPAY_PUBLIC_URL=\"https://saccopay-nancy.fly.dev\" \\"
echo "         SMS_ENABLED=\"1\""
echo ""
echo "8. Deploy:"
echo "     C:\\Users\\NANCY10\\.fly\\bin\\flyctl.exe deploy"
echo ""
echo "9. Run migrations + create super admin:"
echo "     flyctl.exe ssh console --pty -C \"python manage.py migrate\""
echo "     flyctl.exe ssh console --pty -C \"python manage.py seed_sms_templates\""
echo "     flyctl.exe ssh console --pty -C \"python manage.py create_prod_superuser\""
echo ""
echo "10. Smoke test:"
echo "     curl https://saccopay-nancy.fly.dev/api/v1/health/?db=1"
echo "     # expected: {\"status\":\"ok\",\"service\":\"saccopay\",\"db\":\"ok\"}"
echo ""
echo "════════════════════════════════════════════════════════════════════════════════"