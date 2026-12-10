"""HTTP-triggerable cron endpoints for external schedulers."""
from __future__ import annotations

import os

from django.core.management import call_command
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST


def _authorized(request) -> bool:
    """
    Require a shared secret via `X-Cron-Token` header.
    Falls back to `?token=` query param — some free schedulers don't
    support custom headers.
    """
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
    Runs all three daily commands in one request. Called by cron-job.org.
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