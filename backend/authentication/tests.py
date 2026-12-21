import json
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, SimpleTestCase, TestCase, override_settings

from .console_auth import CONSOLE_SESSION_KEY
from .models import EmailVerificationToken


@override_settings(
    CONSOLE_PASSWORD="console-test-password",
    SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    DEBUG=False,
)
class AdminConsolePasswordTests(SimpleTestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def _csrf_token_from_login(self):
        response = self.client.get("/console/")
        match = re.search(
            rb'name="csrfmiddlewaretoken" value="([^"]+)"',
            response.content,
        )
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def test_console_and_data_apis_require_password_session(self):
        response = self.client.get("/console/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'type="password"')
        self.assertNotContains(response, "Live Production Operations")
        self.assertEqual(self.client.get("/api/llm/usage/").status_code, 403)
        self.assertEqual(
            self.client.get(
                "/api/auth/admin/users/?admin_user_id=111822298300726667407"
            ).status_code,
            403,
        )

    def test_correct_password_opens_session_and_logout_closes_it(self):
        csrf_token = self._csrf_token_from_login()
        response = self.client.post(
            "/console/",
            {"password": "console-test-password"},
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 302)
        self.assertIs(self.client.session.get(CONSOLE_SESSION_KEY), True)

        response = self.client.post(
            "/console/",
            {"action": "logout"},
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(CONSOLE_SESSION_KEY, self.client.session)

    def test_console_admin_api_mutations_require_csrf(self):
        csrf_token = self._csrf_token_from_login()
        self.client.post(
            "/console/",
            {"password": "console-test-password"},
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        response = self.client.post(
            "/api/auth/admin/users/",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            "/api/auth/admin/users/",
            data="{}",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 400)

    def test_wrong_password_does_not_create_console_session(self):
        csrf_token = self._csrf_token_from_login()
        response = self.client.post(
            "/console/",
            {"password": "wrong-password"},
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 401)
        self.assertNotIn(CONSOLE_SESSION_KEY, self.client.session)

    @override_settings(DEBUG=True, CONSOLE_PASSWORD="")
    def test_unconfigured_password_disables_console_even_in_debug(self):
        self.assertEqual(self.client.get("/console/").status_code, 503)
        self.assertEqual(self.client.get("/api/llm/usage/").status_code, 403)
        self.assertEqual(
            self.client.get(
                "/api/auth/admin/users/?admin_user_id=111822298300726667407"
            ).status_code,
            403,
        )

    def test_console_branding_and_closi_csrf_origin(self):
        response = self.client.get("/console/")
        self.assertContains(response, "Closi AI — Admin Console Login")

        csrf_token = self._csrf_token_from_login()
        login_res = self.client.post(
            "/console/",
            {"password": "console-test-password"},
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_ORIGIN="https://api.closi.online",
            HTTP_HOST="api.closi.online",
        )
        self.assertEqual(login_res.status_code, 302)

    def test_public_base_url_prefers_closi_over_render_external_url(self):
        from unittest.mock import patch
        from django.test import RequestFactory
        from .views import _get_public_base_url

        factory = RequestFactory()
        req = factory.get("/api/auth/signup/", HTTP_HOST="api.closi.online", secure=True)

        with patch.dict("os.environ", {"RENDER_EXTERNAL_URL": "https://amour-ai-v3e4.onrender.com"}, clear=False):
            with patch.dict("os.environ", {"BACKEND_PUBLIC_URL": ""}, clear=False):
                self.assertEqual(_get_public_base_url(req), "https://api.closi.online")
                self.assertEqual(_get_public_base_url(), "https://api.closi.online")


class UsernameSelectionAndUniquenessTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.existing = get_user_model().objects.create_user(
            email="existing@example.com",
            name="Existing User",
            username="Ari_Studio",
            password="testpassword123",
        )

    def test_db_enforces_case_insensitive_unique_username(self):
        self.assertEqual(self.existing.username, "ari_studio")
        User = get_user_model()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.bulk_create([
                    User(
                        id="dup-id-1",
                        namespace="dup-id-1",
                        email="dup@example.com",
                        username="ARI_STUDIO",
                    )
                ])

    def test_check_username_endpoint_handles_availability_and_validation(self):
        r_taken = self.client.get("/api/auth/check-username/?username=ARI_STUDIO")
        self.assertEqual(r_taken.status_code, 200)
        self.assertFalse(r_taken.json()["available"])

        r_self = self.client.get(
            f"/api/auth/check-username/?username=ari_studio&exclude_user_id={self.existing.id}"
        )
        self.assertEqual(r_self.status_code, 200)
        self.assertTrue(r_self.json()["available"])

        r_bad = self.client.get("/api/auth/check-username/?username=a")
        self.assertEqual(r_bad.status_code, 200)
        self.assertFalse(r_bad.json()["available"])

        r_ok = self.client.get("/api/auth/check-username/?username=nova_2027")
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["available"])

    @patch("authentication.views.send_verification_email", return_value=True)
    def test_signup_stores_chosen_username_and_confirm_applies_it(self, _mock_email):
        # Reject taken username (case-insensitive)
        taken_res = self.client.post(
            "/api/auth/signup/",
            data=json.dumps({
                "name": "New User",
                "username": "ARI_STUDIO",
                "email": "new@example.com",
                "password": "password123",
            }),
            content_type="application/json",
        )
        self.assertEqual(taken_res.status_code, 400)

        # Reject invalid username
        bad_res = self.client.post(
            "/api/auth/signup/",
            data=json.dumps({
                "name": "New User",
                "username": "bad!name",
                "email": "new@example.com",
                "password": "password123",
            }),
            content_type="application/json",
        )
        self.assertEqual(bad_res.status_code, 400)

        # Accept unique username
        ok_res = self.client.post(
            "/api/auth/signup/",
            data=json.dumps({
                "name": "New User",
                "username": "Hana_Sky",
                "email": "new@example.com",
                "password": "password123",
            }),
            content_type="application/json",
        )
        self.assertEqual(ok_res.status_code, 200)

        token_obj = EmailVerificationToken.objects.get(email="new@example.com", is_used=False)
        confirm_res = self.client.post(
            "/api/auth/confirm-email/",
            data=json.dumps({"email": "new@example.com", "code": token_obj.code}),
            content_type="application/json",
        )
        self.assertEqual(confirm_res.status_code, 200)
        self.assertFalse(confirm_res.json()["username_conflict"])
        self.assertEqual(confirm_res.json()["user"]["username"], "hana_sky")

    @patch("authentication.views.send_verification_email", return_value=True)
    def test_confirm_email_handles_username_race_conflict_safely(self, _mock_email):
        self.client.post(
            "/api/auth/signup/",
            data=json.dumps({
                "name": "Racer",
                "username": "contested_name",
                "email": "racer@example.com",
                "password": "password123",
            }),
            content_type="application/json",
        )
        get_user_model().objects.create_user(
            email="winner@example.com",
            name="Winner",
            username="contested_name",
            password="password123",
        )
        token_obj = EmailVerificationToken.objects.get(email="racer@example.com", is_used=False)
        confirm_res = self.client.post(
            "/api/auth/confirm-email/",
            data=json.dumps({"email": "racer@example.com", "code": token_obj.code}),
            content_type="application/json",
        )
        self.assertEqual(confirm_res.status_code, 200)
        self.assertTrue(confirm_res.json()["username_conflict"])
        self.assertTrue(confirm_res.json()["user"]["username"].startswith("user_"))

    def test_google_auth_flags_new_user_only_on_first_login(self):
        first = self.client.post(
            "/api/auth/google/",
            data=json.dumps({
                "profile": {
                    "id": "google-sub-999",
                    "email": "gnew@example.com",
                    "name": "Google New",
                }
            }),
            content_type="application/json",
        )
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json()["is_new_user"])
        self.assertTrue(first.json()["user"]["username"].startswith("user_"))

        second = self.client.post(
            "/api/auth/google/",
            data=json.dumps({
                "profile": {
                    "id": "google-sub-999",
                    "email": "gnew@example.com",
                    "name": "Google New",
                }
            }),
            content_type="application/json",
        )
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.json()["is_new_user"])


class TokenRefreshEndpointTests(TestCase):
    def setUp(self):
        self.client = Client()
        User = get_user_model()
        self.user = User.objects.create_user(
            email="refresh@example.com",
            name="Refresh User",
            password="testpassword123",
        )

    def test_valid_refresh_returns_fresh_token_pair(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        refresh = RefreshToken.for_user(self.user)
        res = self.client.post(
            "/api/auth/refresh/",
            data=json.dumps({"refresh_token": str(refresh)}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body.get("access_token"))
        self.assertTrue(body.get("refresh_token"))

        # Returned access token works on strict IsAuthenticated endpoint
        me_res = self.client.get(
            "/api/auth/me/",
            HTTP_AUTHORIZATION=f"Bearer {body['access_token']}",
        )
        self.assertEqual(me_res.status_code, 200)

    def test_missing_invalid_or_deleted_user_refresh_rejected(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        missing = self.client.post(
            "/api/auth/refresh/",
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(missing.status_code, 400)

        invalid = self.client.post(
            "/api/auth/refresh/",
            data=json.dumps({"refresh_token": "not-a-valid-jwt"}),
            content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 401)

        refresh = RefreshToken.for_user(self.user)
        self.user.delete()
        deleted = self.client.post(
            "/api/auth/refresh/",
            data=json.dumps({"refresh_token": str(refresh)}),
            content_type="application/json",
        )
        self.assertEqual(deleted.status_code, 401)


@override_settings(
    CONSOLE_PASSWORD="console-test-password",
    SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    DEBUG=False,
)
class AdminConsoleDashboardRenderTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        User = get_user_model()
        User.objects.create_user(
            email="super1@example.com",
            name="Super One",
            password="testpassword123",
            is_staff=True,
            is_superuser=True,
        )
        User.objects.create_user(
            email="super2@example.com",
            name="Super Two",
            password="testpassword123",
            is_staff=True,
            is_superuser=True,
        )

    def test_authenticated_console_renders_charts_no_hearts_and_live_stats(self):
        from response_generator.models import LLMRequestMetric

        LLMRequestMetric.objects.create(
            provider="groq",
            model="llama-3.3-70b-versatile",
            purpose="chat",
            status="success",
            duration_ms=250,
            input_tokens=80,
            output_tokens=40,
            response_status=200,
        )
        login_page = self.client.get("/console/")
        csrf_match = re.search(
            rb'name="csrfmiddlewaretoken" value="([^"]+)"',
            login_page.content,
        )
        self.assertIsNotNone(csrf_match)
        csrf_token = csrf_match.group(1).decode()
        self.client.post(
            "/console/",
            {"password": "console-test-password"},
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        page = self.client.get("/console/")
        self.assertEqual(page.status_code, 200)
        html = page.content.decode("utf-8")
        self.assertIn('viewBox="-70 -70 442 382"', html)
        self.assertIn("2 superusers", html)
        self.assertIn('id="tab-count-llm">1<', html)
        for chart_id in ("llm-hourly-chart", "llm-outcome-chart", "llm-daily-chart", "llm-model-chart", "llm-sync-status"):
            self.assertIn(f'id="{chart_id}"', html)
        self.assertIn("Manual refresh only", html)
        self.assertNotIn("Auto-refreshes every 30s", html)
        self.assertNotIn("setInterval(", html)
        self.assertNotIn("visibilitychange", html)
        non_ascii = {ch for ch in html if ord(ch) > 127}
        self.assertTrue(non_ascii.issubset({"·", "—"}), f"Unexpected non-ASCII chars: {non_ascii}")

        users_res = self.client.get("/api/auth/admin/users/")
        self.assertEqual(users_res.status_code, 200)
        self.assertIn("no-store", users_res["Cache-Control"])
        self.assertEqual(users_res.json()["stats"]["superuser_users"], 2)
