"""
Prove 30-day grace + full lockout behaviour.

Design notes (read before editing):
  * "/accounts/login/" is an EXEMPT path — it must never be blocked by the
    license middleware. When the tester is already authenticated (via
    force_login), Django's own LoginView redirects away from /login/ — that
    redirect is NOT a license block. Tests therefore inspect the *URL* being
    redirected to, never just "is there a 302".
  * The X-SaccoPay-Grace-Days header is only attached to NON-exempt paths.
    Exempt paths (login, health, license-expired) short-circuit before the
    header is added. Tests for the header therefore hit a non-exempt path.
"""
from __future__ import annotations

from datetime import date, timedelta

from django.test import TestCase, Client

from accounts.models import Role, User
from saccos.services.license import extend_subscription, force_lock, unlock
from saccos.services.sacco import create_sacco_with_admin


class LicenseLockoutTests(TestCase):
    def setUp(self):
        self.res = create_sacco_with_admin(
            name="Lockout SACCO",
            district="Kampala",
            support_phone="+256700111000",
            subscription_expiry=date.today() + timedelta(days=30),
            chairperson_name="Chair Person",
            chairperson_phone="+256700111001",
            treasurer_name="Treasurer Person",
            treasurer_phone="+256700111002",
        )

    # ------------------------------------------------------------------
    # Pure property tests — no HTTP, no middleware involved
    # ------------------------------------------------------------------
    def test_active_sacco_has_full_access(self):
        sacco = self.res.sacco
        self.assertEqual(sacco.license_status, "ACTIVE")
        self.assertFalse(sacco.is_locked_out)
        self.assertFalse(sacco.is_in_grace_period)

    def test_grace_period(self):
        sacco = self.res.sacco
        sacco.subscription_expiry = date.today() - timedelta(days=1)
        sacco.save()
        self.assertEqual(sacco.license_status, "GRACE")
        self.assertFalse(sacco.is_locked_out)
        self.assertTrue(sacco.is_in_grace_period)
        self.assertEqual(sacco.days_until_lockout, 29)

    def test_locked_after_grace(self):
        sacco = self.res.sacco
        sacco.subscription_expiry = date.today() - timedelta(days=31)
        sacco.save()
        self.assertEqual(sacco.license_status, "LOCKED")
        self.assertTrue(sacco.is_locked_out)
        self.assertEqual(sacco.days_until_lockout, 0)

    def test_forced_lock(self):
        sacco = self.res.sacco
        force_lock(sacco=sacco)
        self.assertTrue(sacco.is_locked_out)
        self.assertEqual(sacco.license_status, "FORCED_LOCK")

    def test_extend_clears_forced_lock(self):
        sacco = self.res.sacco
        force_lock(sacco=sacco)
        self.assertTrue(sacco.is_locked_out)
        extend_subscription(sacco=sacco, new_expiry=date.today() + timedelta(days=60))
        self.assertFalse(sacco.is_locked_out)
        self.assertEqual(sacco.license_status, "ACTIVE")

    def test_unlock_early_when_forced(self):
        sacco = self.res.sacco
        force_lock(sacco=sacco)
        unlock(sacco=sacco)
        self.assertFalse(sacco.is_locked_out)
        self.assertEqual(sacco.license_status, "ACTIVE")

    # ------------------------------------------------------------------
    # HTTP behaviour — lockout redirects
    # ------------------------------------------------------------------
    def test_dashboard_redirects_to_lockout_page_when_locked(self):
        """SACCO_ADMIN on a locked SACCO is redirected to /accounts/license-expired/."""
        force_lock(sacco=self.res.sacco)
        client = Client()
        client.force_login(self.res.treasurer)
        resp = client.get("/saccos/dashboard/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/accounts/license-expired/", resp.url)

    def test_member_redirected_to_member_lockout_page_when_locked(self):
        """MEMBERS on a locked SACCO go to /me/license-expired/."""
        member = User.objects.create_user(
            phone_number="+256700111999",
            password="1234",
            full_name="Test Member",
            role=Role.MEMBER,
            sacco=self.res.sacco,
            member_number="M-TEST",
        )
        force_lock(sacco=self.res.sacco)
        client = Client()
        client.force_login(member)
        resp = client.get("/me/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/me/license-expired/", resp.url)

    def test_anonymous_user_not_redirected_to_lockout_page(self):
        """
        Anonymous requests must not hit the license middleware at all.

        Two invariants hold regardless of what the underlying view does:
          1. The response is NEVER a redirect to a license-expired page.
          2. If it IS a redirect (any reason), the target is not a license page.

        At Phase 4, /saccos/dashboard/ is a plain TemplateView with no
        login requirement, so it returns 200. Phase 5 will replace it with a
        LoginRequiredMixin-protected view returning 302 → /accounts/login/.
        Both are acceptable — what matters here is that the license middleware
        did not intercept the anonymous request.
        """
        force_lock(sacco=self.res.sacco)
        client = Client()  # NOT logged in
        resp = client.get("/saccos/dashboard/")

        # Invariant 1: never a license-page redirect.
        if resp.status_code == 302:
            self.assertNotIn(
                "/license-expired/", resp.url,
                msg="License middleware must not fire for anonymous requests.",
            )

        # Invariant 2: if the view itself requires login (Phase 5+), it
        # redirects to /accounts/login/, not to a license page.
        if resp.status_code == 302:
            self.assertIn("/accounts/login/", resp.url)

    # ------------------------------------------------------------------
    # HTTP behaviour — exempt paths
    # ------------------------------------------------------------------
    def test_exempt_paths_not_redirected_to_lockout_when_locked(self):
        """
        Exempt paths (login, health, license-expired) must not be *license-blocked*.
        They may still do their own redirect for other reasons (e.g. /login/ with an
        already-logged-in user redirects to LOGIN_REDIRECT_URL — that's Django, not us).
        The invariant is: none of them redirects TO a license-expired page.
        """
        force_lock(sacco=self.res.sacco)
        client = Client()
        client.force_login(self.res.treasurer)

        for path in (
            "/accounts/login/",
            "/accounts/license-expired/",
            "/me/license-expired/",
            "/api/v1/health/",
            "/api/v1/login/",
        ):
            resp = client.get(path)
            if resp.status_code == 302:
                # Only acceptable redirect target is NOT a license page.
                self.assertNotIn(
                    "/license-expired/", resp.url,
                    msg=f"Exempt path {path} was blocked by the license middleware "
                        f"(redirected to {resp.url}).",
                )

    def test_api_login_endpoint_is_exempt(self):
        """
        /api/v1/login/ is exempt so users can see the lockout message
        even when their SACCO is locked. Middleware must NOT block it.
        """
        force_lock(sacco=self.res.sacco)
        client = Client()
        client.force_login(self.res.treasurer)
        resp = client.get("/api/v1/login/")
        if resp.status_code == 403:
            self.fail(
                "Login endpoint was blocked by license middleware — "
                "it must be exempt so users can see the lockout message."
            )
        self.assertIn(resp.status_code, (200, 405))

    def test_health_endpoint_reachable_when_locked(self):
        force_lock(sacco=self.res.sacco)
        client = Client()
        client.force_login(self.res.treasurer)
        resp = client.get("/api/v1/health/")
        self.assertEqual(resp.status_code, 200)

    # ------------------------------------------------------------------
    # HTTP behaviour — grace period header
    # ------------------------------------------------------------------
    def test_grace_period_passes_through_with_header(self):
        """
        Grace (not yet locked) passes non-exempt requests but sets
        X-SaccoPay-Grace-Days on the response.

        We hit /superadmin/ — an exempt path from the LICENSE middleware's
        perspective, but not from SaccoIsolationMiddleware's perspective.
        Wait, /superadmin/ is also license-exempt. So the license middleware
        short-circuits for superadmins... but our user is a SACCO_ADMIN.
        /superadmin/ is in EXEMPT_PREFIXES, so license middleware returns
        before setting the header.

        So use a *non-exempt* path. /saccos/dashboard/ is not exempt for
        SACCO_ADMIN. In grace period, license middleware passes through
        AND sets the header. That's the exact behaviour we're testing.
        """
        sacco = self.res.sacco
        sacco.subscription_expiry = date.today() - timedelta(days=5)
        sacco.save()
        self.assertTrue(sacco.is_in_grace_period)

        client = Client()
        client.force_login(self.res.treasurer)
        resp = client.get("/saccos/dashboard/")
        # Non-exempt path: passes because grace (not locked), but header must be set.
        self.assertEqual(resp.status_code, 200)
        self.assertIn("X-SaccoPay-Grace-Days", resp)
        self.assertEqual(
            resp["X-SaccoPay-Grace-Days"], str(sacco.days_until_lockout)
        )

    def test_active_subscription_has_no_grace_header(self):
        """When fully active (not expired), no header — the UI doesn't need it."""
        client = Client()
        client.force_login(self.res.treasurer)
        resp = client.get("/saccos/dashboard/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("X-SaccoPay-Grace-Days", resp)