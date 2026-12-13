"""End-to-end tests for MSG91 OTP Widget integration (Customer + Admin Web)."""

from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.authentication.models import OTPThrottle

ADMIN_PASSWORD = "UMSMart@Admin2026"
ADMIN_EMAIL = "nagendrajoe@gmail.com"
CUSTOMER_EMAIL = "shopper@example.com"
WIDGET_ID = "366c63683665373437363832"
WIDGET_TOKEN = "pub_widget_token_demo"
SERVER_AUTH_KEY = "srv_secret_authkey_demo"


def _mock_msg91_ok(identifier: str):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "type": "success",
        "message": identifier,
    }
    return resp


def _mock_msg91_fail():
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "type": "error",
        "message": "Invalid access token",
    }
    return resp


@override_settings(
    OTP_RESEND_COOLDOWN_SECONDS=0,
    MSG91_OTP_ENABLED=True,
    MSG91_WIDGET_ID=WIDGET_ID,
    MSG91_TOKEN_AUTH=WIDGET_TOKEN,
    MSG91_AUTH_KEY=SERVER_AUTH_KEY,
)
class Msg91WidgetAuthTests(TestCase):
    def setUp(self):
        cache.clear()
        OTPThrottle.objects.all().delete()
        self.admin = User.objects.create_user(
            username="admin",
            email=ADMIN_EMAIL,
            password=ADMIN_PASSWORD,
            role=UserRole.ADMIN,
            is_email_verified=True,
        )
        self.client = APIClient()

    def test_widget_config_exposes_public_fields_and_hides_server_authkey(self):
        res = self.client.get("/api/auth/otp-widget/config/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["provider"], "msg91")
        self.assertTrue(res.data["enabled"])
        self.assertEqual(res.data["widget_id"], WIDGET_ID)
        self.assertEqual(res.data["token_auth"], WIDGET_TOKEN)
        self.assertIn(
            "https://verify.msg91.com/otp-provider.js",
            res.data["script_urls"],
        )
        self.assertIn(
            "https://verify.phone91.com/otp-provider.js",
            res.data["script_urls"],
        )
        raw_json = str(res.data)
        self.assertNotIn(SERVER_AUTH_KEY, raw_json)
        self.assertNotIn("authkey", raw_json)

    @override_settings(MSG91_TOKEN_AUTH="", MSG91_AUTH_KEY="")
    def test_widget_config_falls_back_to_local_when_tokens_unconfigured(self):
        res = self.client.get("/api/auth/otp-widget/config/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["provider"], "local")
        self.assertFalse(res.data["enabled"])
        self.assertEqual(res.data["widget_id"], WIDGET_ID)
        self.assertEqual(res.data["token_auth"], "")

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_customer_msg91_email_login_creates_account_and_session(self, mock_post):
        send_res = self.client.post(
            "/api/customer/send-otp/",
            {"email": CUSTOMER_EMAIL},
            format="json",
        )
        self.assertEqual(send_res.status_code, 200)
        self.assertEqual(send_res.data["provider"], "msg91")
        self.assertEqual(send_res.data["delivery_channel"], "EMAIL")
        self.assertEqual(send_res.data["msg91_identifier"], CUSTOMER_EMAIL)
        self.assertNotIn("dev_otp", send_res.data)

        mock_post.return_value = _mock_msg91_ok(CUSTOMER_EMAIL)

        verify_res = self.client.post(
            "/api/customer/verify-otp/",
            {
                "email": CUSTOMER_EMAIL,
                "msg91_access_token": "tok_customer_valid_1",
            },
            format="json",
        )
        self.assertEqual(verify_res.status_code, 200, verify_res.data)
        self.assertEqual(verify_res.data["user"]["role"], "CUSTOMER")
        self.assertEqual(verify_res.data["user"]["email"], CUSTOMER_EMAIL)
        self.assertTrue(verify_res.data["user"]["is_email_verified"])
        self.assertTrue(verify_res.data["is_new_customer"])
        self.assertIsNotNone(verify_res.cookies.get(settings.SESSION_COOKIE_NAME))

        # Replay of the exact same MSG91 access token must be blocked
        self.client.post(
            "/api/customer/send-otp/",
            {"email": CUSTOMER_EMAIL},
            format="json",
        )
        replay_res = self.client.post(
            "/api/customer/verify-otp/",
            {
                "email": CUSTOMER_EMAIL,
                "msg91_access_token": "tok_customer_valid_1",
            },
            format="json",
        )
        self.assertEqual(replay_res.status_code, 400)
        self.assertEqual(replay_res.data["error"]["code"], "otp_already_used")

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_customer_msg91_rejects_mismatched_email_token(self, mock_post):
        self.client.post(
            "/api/customer/send-otp/",
            {"email": CUSTOMER_EMAIL},
            format="json",
        )
        # Token proves a different email address than the claimed one
        mock_post.return_value = _mock_msg91_ok("other@example.com")

        verify_res = self.client.post(
            "/api/customer/verify-otp/",
            {
                "email": CUSTOMER_EMAIL,
                "msg91_access_token": "tok_wrong_email",
            },
            format="json",
        )
        self.assertEqual(verify_res.status_code, 400)
        self.assertEqual(verify_res.data["error"]["code"], "otp_invalid")

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_admin_mfa_msg91_requires_password_first_and_mints_session(self, mock_post):
        mock_post.return_value = _mock_msg91_ok(ADMIN_EMAIL)

        # Attempting MFA verify before password step must fail closed
        bypass = self.client.post(
            "/api/admin/verify-mfa/",
            {"msg91_access_token": "tok_admin_without_pwd"},
            format="json",
        )
        self.assertEqual(bypass.status_code, 400)
        self.assertEqual(bypass.data["error"]["code"], "otp_not_requested")

        # Step 1: password verified -> challenge issued
        login_res = self.client.post(
            "/api/admin/login/",
            {"username": "admin", "password": ADMIN_PASSWORD},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.data["provider"], "msg91")
        self.assertEqual(login_res.data["msg91_identifier"], ADMIN_EMAIL)

        # Step 2: MSG91 widget token verified -> admin session created
        mfa_res = self.client.post(
            "/api/admin/verify-mfa/",
            {"msg91_access_token": "tok_admin_valid_1"},
            format="json",
        )
        self.assertEqual(mfa_res.status_code, 200, mfa_res.data)
        self.assertEqual(mfa_res.data["user"]["role"], "ADMIN")
        self.assertIsNotNone(mfa_res.cookies.get(settings.SESSION_COOKIE_NAME))

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_admin_forgot_and_change_password_work_with_msg91(self, mock_post):
        mock_post.return_value = _mock_msg91_ok(ADMIN_EMAIL)

        forgot_res = self.client.post(
            "/api/admin/forgot-password/",
            {"email": ADMIN_EMAIL},
            format="json",
        )
        self.assertEqual(forgot_res.status_code, 200)
        self.assertEqual(forgot_res.data["provider"], "msg91")

        verify_reset = self.client.post(
            "/api/admin/verify-reset-otp/",
            {"email": ADMIN_EMAIL, "msg91_access_token": "tok_reset_valid_1"},
            format="json",
        )
        self.assertEqual(verify_reset.status_code, 200, verify_reset.data)
        self.assertIn("reset_token", verify_reset.data)

        # Rejected token from MSG91 fails cleanly
        mock_post.return_value = _mock_msg91_fail()
        self.client.post(
            "/api/admin/forgot-password/",
            {"email": ADMIN_EMAIL},
            format="json",
        )
        bad_reset = self.client.post(
            "/api/admin/verify-reset-otp/",
            {"email": ADMIN_EMAIL, "msg91_access_token": "tok_bad"},
            format="json",
        )
        self.assertEqual(bad_reset.status_code, 400)
        self.assertEqual(bad_reset.data["error"]["code"], "otp_invalid")

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_four_digit_otp_length_and_payload_validation_everywhere(self, mock_post):
        cfg_res = self.client.get("/api/auth/otp-widget/config/")
        self.assertEqual(cfg_res.status_code, 200)
        self.assertEqual(cfg_res.data["otp_length"], 4)

        # Customer 4-digit Email OTP + MSG91 token
        send_res = self.client.post(
            "/api/customer/send-otp/",
            {"email": "customer4d@example.com"},
            format="json",
        )
        self.assertEqual(send_res.status_code, 200)
        self.assertEqual(send_res.data["otp_length"], 4)
        self.assertEqual(send_res.data["delivery_channel"], "EMAIL")

        mock_post.return_value = _mock_msg91_ok("customer4d@example.com")
        verify_res = self.client.post(
            "/api/customer/verify-otp/",
            {
                "email": "customer4d@example.com",
                "code": "0711",
                "msg91_access_token": "tok_4digit_demo_cust",
            },
            format="json",
        )
        self.assertEqual(verify_res.status_code, 200, verify_res.data)

        # Admin MFA 4-digit code + MSG91 token
        admin_client = APIClient()
        login_res = admin_client.post(
            "/api/admin/login/",
            {"username": "admin", "password": ADMIN_PASSWORD},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.data["otp_length"], 4)

        mock_post.return_value = _mock_msg91_ok(ADMIN_EMAIL)
        mfa_res = admin_client.post(
            "/api/admin/verify-mfa/",
            {"code": "0711", "msg91_access_token": "tok_4digit_demo_admin"},
            format="json",
        )
        self.assertEqual(mfa_res.status_code, 200, mfa_res.data)

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_customer_email_change_via_msg91_tokens(self, mock_post):
        old_email = "msg91.old@example.com"
        new_email = "msg91.new@example.com"

        self.client.post("/api/customer/send-otp/", {"email": old_email}, format="json")
        mock_post.return_value = _mock_msg91_ok(old_email)
        self.client.post(
            "/api/customer/verify-otp/",
            {"email": old_email, "msg91_access_token": "tok_login"},
            format="json",
        )

        # Step 1 & 2: old email OTP via MSG91
        r1 = self.client.post(
            "/api/customer/email-change/send-old-otp/",
            {"old_email": old_email},
            format="json",
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.data["provider"], "msg91")

        mock_post.return_value = _mock_msg91_ok(old_email)
        r2 = self.client.post(
            "/api/customer/email-change/verify-old-otp/",
            {"old_email": old_email, "code": "1234", "msg91_access_token": "tok_old"},
            format="json",
        )
        self.assertEqual(r2.status_code, 200, r2.data)
        token = r2.data["change_token"]

        # Step 3 & 4: new email OTP via MSG91
        r3 = self.client.post(
            "/api/customer/email-change/send-new-otp/",
            {"change_token": token, "new_email": new_email},
            format="json",
        )
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(r3.data["provider"], "msg91")

        mock_post.return_value = _mock_msg91_ok(new_email)
        r4 = self.client.post(
            "/api/customer/email-change/verify-new-otp/",
            {
                "change_token": token,
                "new_email": new_email,
                "code": "5678",
                "msg91_access_token": "tok_new",
            },
            format="json",
        )
        self.assertEqual(r4.status_code, 200, r4.data)
        self.assertEqual(r4.data["user"]["email"], new_email)




@override_settings(MSG91_OTP_ENABLED=True, MSG91_AUTH_KEY=SERVER_AUTH_KEY)
class WidgetReplayPersistenceTests(TestCase):
    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_replay_stays_blocked_after_cache_is_cleared(self, mock_post):
        from apps.authentication.services.msg91_service import verify_widget_access_token
        from apps.authentication.models import ConsumedWidgetToken
        from common.exceptions import ValidationError

        mock_post.return_value = _mock_msg91_ok(CUSTOMER_EMAIL)
        verify_widget_access_token(access_token="replay-test-token", expected_email=CUSTOMER_EMAIL)
        self.assertNotEqual(ConsumedWidgetToken.objects.get().token_hash, "replay-test-token")
        cache.clear()
        with self.assertRaises(ValidationError) as error:
            verify_widget_access_token(access_token="replay-test-token", expected_email=CUSTOMER_EMAIL)
        self.assertEqual(error.exception.code, "otp_already_used")
        self.assertEqual(mock_post.call_count, 1)

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_identity_mismatch_does_not_consume_token(self, mock_post):
        from apps.authentication.services.msg91_service import verify_widget_access_token
        from apps.authentication.models import ConsumedWidgetToken
        from common.exceptions import ValidationError

        mock_post.return_value = _mock_msg91_ok(CUSTOMER_EMAIL)
        with self.assertRaises(ValidationError):
            verify_widget_access_token(access_token="mismatch-test-token", expected_email="wrong@example.com")
        self.assertFalse(ConsumedWidgetToken.objects.exists())
        result = verify_widget_access_token(access_token="mismatch-test-token", expected_email=CUSTOMER_EMAIL)
        self.assertTrue(result["verified"])

    @patch("apps.authentication.services.msg91_service.requests.post")
    def test_unique_constraint_rejects_race_after_precheck(self, mock_post):
        from apps.authentication.models import ConsumedWidgetToken
        from apps.authentication.services.msg91_service import verify_widget_access_token
        from common.exceptions import ValidationError
        from hashlib import sha256

        token = "simulated-race-token"
        ConsumedWidgetToken.objects.create(token_hash=sha256(token.encode()).hexdigest())
        mock_post.return_value = _mock_msg91_ok(CUSTOMER_EMAIL)
        with patch.object(ConsumedWidgetToken.objects, "filter") as precheck:
            precheck.return_value.exists.return_value = False
            with self.assertRaises(ValidationError) as error:
                verify_widget_access_token(access_token=token, expected_email=CUSTOMER_EMAIL)
        self.assertEqual(error.exception.code, "otp_already_used")
        self.assertEqual(ConsumedWidgetToken.objects.count(), 1)
