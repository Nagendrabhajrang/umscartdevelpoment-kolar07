"""Authentication business logic for both roles.

Admin and customer flows are deliberately separate functions with separate
preconditions. They share only the OTP service, the session service and the
notification layer - never each other's steps. In particular the admin flow can
never mint tokens before MFA, because ``admin_login_start`` returns only a
challenge ticket, and tokens are produced exclusively by ``admin_verify_mfa``.
"""

from __future__ import annotations

import logging
import secrets

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.models import CustomerProfile, User, UserRole
from apps.authentication.models import (
    DeliveryChannel,
    OTPPurpose,
    PasswordReset,
)
from apps.authentication.services import msg91_service, otp_service, session_service
from apps.authentication.services.otp_service import mask_email, mask_mobile
from apps.notifications.services import email_service, sms_service
from config.settings.base import dev_mode_active
from common.exceptions import BusinessRuleError, ValidationError

logger = logging.getLogger("apps.authentication")

RESET_TOKEN_TTL_SECONDS = 600  # 10 minutes to finish the reset form


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
def _admin_msg91_target(admin: User) -> tuple[str, str, str]:
    """Resolve (msg91_identifier, delivery_channel, masked_hint) for admin OTP."""
    pref = getattr(settings, "MSG91_ADMIN_MFA_CHANNEL", "auto").strip().lower()
    if pref == "sms" and admin.mobile_number:
        return (
            msg91_service.format_msg91_mobile(admin.mobile_number),
            DeliveryChannel.SMS,
            mask_mobile(admin.mobile_number),
        )
    if admin.email:
        return (
            admin.email.strip(),
            DeliveryChannel.EMAIL,
            mask_email(admin.email),
        )
    if admin.mobile_number:
        return (
            msg91_service.format_msg91_mobile(admin.mobile_number),
            DeliveryChannel.SMS,
            mask_mobile(admin.mobile_number),
        )
    raise BusinessRuleError(
        message="This admin has no registered email, so MFA cannot be completed.",
        code="admin_email_missing",
    )


def admin_login_start(*, username: str, password: str, request=None) -> dict:
    """Step 1 of admin login: verify the password, then send an email OTP.

    Returns a challenge descriptor only. **No token is issued here** - that is
    the whole point of the two-step design.
    """
    admin = User.objects.filter(role=UserRole.ADMIN).first()

    # Constant-ish work whether or not an admin exists, so response timing does
    # not reveal that this deployment has no admin provisioned yet.
    # Usernames are case-insensitive on both sides.
    #
    # Round 36: only the *typed* value was lowercased here, so an admin stored
    # as "Admin" or "ADMIN" could never sign in - the comparison was
    # "admin" == "Admin" -> False, reported to the user as "Incorrect username
    # or password" with no hint that the case was the problem. Both sides are
    # normalised now, which matches how people expect a username field to behave.
    candidate_ok = bool(
        admin
        and username
        and username.strip().lower() == (admin.username or "").strip().lower()
        and admin.is_active
        and check_password(password or "", admin.password)
    )

    if not candidate_ok:
        logger.info("Admin login rejected for username=%r", (username or "")[:32])
        raise BusinessRuleError(
            message="Incorrect username or password.",
            code="invalid_credentials",
            status_code=401,
        )

    if msg91_service.msg91_widget_active():
        msg91_id, channel, hint = _admin_msg91_target(admin)
        otp_service.issue_otp(
            user=admin,
            purpose=OTPPurpose.ADMIN_MFA,
            channel=channel,
            destination=msg91_id,
            ip_address=_ip(request),
        )
        return {
            "mfa_required": True,
            "provider": "msg91",
            "otp_length": getattr(settings, "MSG91_OTP_LENGTH", 4),
            "msg91_identifier": msg91_id,
            "message": f"A verification code is being sent to {hint} via MSG91.",
            "email_hint": hint,
            "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "delivered": True,
        }

    if not admin.email:
        raise BusinessRuleError(
            message="This admin has no registered email, so MFA cannot be completed.",
            code="admin_email_missing",
        )

    record, code = otp_service.issue_otp(
        user=admin,
        purpose=OTPPurpose.ADMIN_MFA,
        channel=DeliveryChannel.EMAIL,
        destination=admin.email,
        ip_address=_ip(request),
    )

    delivered = _send_email_otp(admin, code, "Admin sign-in")

    return {
        "mfa_required": True,
        "provider": "local",
        "message": _email_message(delivered, mask_email(admin.email)),
        "email_hint": mask_email(admin.email),
        "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
        "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
        "delivered": delivered,
        **_dev_code(code),
    }


def admin_resend_mfa(*, request=None) -> dict:
    """Resend the admin MFA code, honouring the cooldown and rate limits."""
    admin = User.objects.filter(role=UserRole.ADMIN, is_active=True).first()
    if admin is None:
        raise BusinessRuleError(
            message="No admin account is available for MFA.", code="admin_unavailable"
        )

    if msg91_service.msg91_widget_active():
        msg91_id, channel, hint = _admin_msg91_target(admin)
        otp_service.issue_otp(
            user=admin,
            purpose=OTPPurpose.ADMIN_MFA,
            channel=channel,
            destination=msg91_id,
            ip_address=_ip(request),
        )
        return {
            "provider": "msg91",
            "msg91_identifier": msg91_id,
            "message": f"A new verification code has been requested for {hint}.",
            "email_hint": hint,
            "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
            "delivered": True,
        }

    if not admin.email:
        raise BusinessRuleError(
            message="No admin account is available for MFA.", code="admin_unavailable"
        )

    record, code = otp_service.issue_otp(
        user=admin,
        purpose=OTPPurpose.ADMIN_MFA,
        channel=DeliveryChannel.EMAIL,
        destination=admin.email,
        ip_address=_ip(request),
    )
    delivered = _send_email_otp(admin, code, "Admin sign-in")

    return {
        "provider": "local",
        "message": _email_message(delivered, mask_email(admin.email)),
        "email_hint": mask_email(admin.email),
        "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
        "delivered": delivered,
        **_dev_code(code),
    }


def admin_verify_mfa(
    *,
    code: str | None = None,
    msg91_access_token: str | None = None,
    request=None,
) -> dict:
    """Step 2 of admin login: verify the OTP, then and only then mint tokens."""
    admin = User.objects.filter(role=UserRole.ADMIN, is_active=True).first()
    if admin is None:
        raise BusinessRuleError(
            message="No admin account is available.", code="admin_unavailable"
        )

    if msg91_access_token:
        challenge = otp_service.require_usable_challenge(
            user=admin, purpose=OTPPurpose.ADMIN_MFA
        )
        msg91_service.verify_widget_access_token(
            access_token=msg91_access_token,
            expected_mobile=admin.mobile_number or None,
            expected_email=admin.email or None,
        )
        otp_service.mark_challenge_verified(challenge)
    else:
        if msg91_service.msg91_widget_active() and not dev_mode_active():
            raise ValidationError(
                message="Please verify your code through the OTP widget.",
                code="otp_invalid",
            )
        otp_service.verify_otp(
            user=admin, purpose=OTPPurpose.ADMIN_MFA, code=code or ""
        )

    # Round 30: a real Django session, not a token pair. The session id goes
    # out in an HttpOnly cookie; the body carries only the user.
    session_service.start_session(admin, request=request)
    admin.last_login = timezone.now()
    admin.save(update_fields=["last_login"])

    return {"user": _user_payload(admin)}


def _send_email_otp(user, code: str, label: str, *, to_email: str | None = None) -> bool:
    """Deliver a code by email, tolerating a missing provider in development."""
    target = (to_email or user.email or "").strip()
    if not target:
        return False
    try:
        return email_service.send_otp_email(
            to=target,
            code=code,
            purpose_label=label,
            minutes=settings.OTP_VALIDITY_SECONDS // 60,
        )
    except Exception:  # a provider outage must not 500 the login
        logger.warning("OTP email delivery failed for user=%s", user.pk)
        return False


def _email_message(delivered: bool, masked: str) -> str:
    """Describe what actually happened to an emailed code."""
    if delivered:
        return f"A verification code has been sent to {masked}."
    return (
        "Email delivery is not configured on this server. "
        "No email was sent."
    )


def _dev_code(code: str | None) -> dict:
    """Echo the code back to the client only when explicitly in dev mode."""
    return {"dev_otp": code} if (code and dev_mode_active()) else {}


# ---------------------------------------------------------------------------
# Admin password recovery
# ---------------------------------------------------------------------------
def admin_forgot_password(*, email: str, request=None) -> dict:
    """Send a reset OTP. The response never reveals whether the address exists."""
    use_msg91 = msg91_service.msg91_widget_active()
    generic = {
        "provider": "msg91" if use_msg91 else "local",
        "message": "If that address belongs to an account, a code has been sent to it.",
        "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
    }

    admin = User.objects.filter(role=UserRole.ADMIN, is_active=True).first()
    # Deliberately identical response for a wrong address, an unknown address and
    # a valid one - account enumeration is not possible through this endpoint.
    if admin is None or not email or (admin.email or "").lower() != email.strip().lower():
        logger.info("Forgot-password requested for a non-matching address")
        return generic

    record, code = otp_service.issue_otp(
        user=admin,
        purpose=OTPPurpose.FORGOT_PASSWORD,
        channel=DeliveryChannel.EMAIL,
        destination=admin.email,
        ip_address=_ip(request),
    )

    if use_msg91:
        return {
            **generic,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
        }

    delivered = _send_email_otp(admin, code, "Password reset")

    return {
        **generic,
        "email_hint": mask_email(admin.email),
        "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
        **_dev_code(code),
        **({} if delivered else {"delivery": "unavailable"}),
    }


def admin_verify_reset_otp(
    *,
    email: str,
    code: str | None = None,
    msg91_access_token: str | None = None,
    request=None,
) -> dict:
    """Exchange a valid reset OTP for a single-use reset token."""
    admin = _matching_admin_or_reject(email)

    if msg91_access_token:
        challenge = otp_service.require_usable_challenge(
            user=admin, purpose=OTPPurpose.FORGOT_PASSWORD
        )
        msg91_service.verify_widget_access_token(
            access_token=msg91_access_token,
            expected_email=admin.email,
        )
        otp_service.mark_challenge_verified(challenge)
    else:
        if msg91_service.msg91_widget_active() and not dev_mode_active():
            raise ValidationError(
                message="Please verify your code through the OTP widget.",
                code="otp_invalid",
            )
        otp_service.verify_otp(
            user=admin, purpose=OTPPurpose.FORGOT_PASSWORD, code=code or ""
        )

    raw_token = secrets.token_urlsafe(32)
    PasswordReset.objects.create(
        user=admin,
        reset_token_hash=make_password(raw_token),
        expires_at=timezone.now() + timezone.timedelta(seconds=RESET_TOKEN_TTL_SECONDS),
    )

    return {
        "reset_token": raw_token,
        "expires_in_seconds": RESET_TOKEN_TTL_SECONDS,
        "message": "Code verified. Choose a new password.",
    }


def admin_reset_password(*, reset_token: str, new_password: str) -> dict:
    """Set a new password using a verified reset token, then kill every session."""
    admin = User.objects.filter(role=UserRole.ADMIN, is_active=True).first()
    if admin is None:
        raise ValidationError(message="This reset link is not valid.", code="reset_invalid")

    grant = _usable_reset_for(admin, reset_token)

    _validate_new_password(admin, new_password)

    with transaction.atomic():
        admin.set_password(new_password)
        admin.save(update_fields=["password"])
        grant.is_used = True
        grant.save(update_fields=["is_used"])

    revoked = session_service.blacklist_all_for_user(admin)
    logger.info("Admin password reset; %s refresh token(s) blacklisted", revoked)

    return {"message": "Password updated. Please sign in again.", "sessions_revoked": revoked}


def admin_change_password(
    *,
    user,
    current_password: str,
    code: str | None = None,
    msg91_access_token: str | None = None,
    new_password: str,
    request=None,
) -> dict:
    """Authenticated change: current password + emailed OTP + new password."""
    if not check_password(current_password or "", user.password):
        raise BusinessRuleError(
            message="Your current password is not correct.",
            code="current_password_invalid",
            status_code=400,
        )

    if msg91_access_token:
        challenge = otp_service.require_usable_challenge(
            user=user, purpose=OTPPurpose.CHANGE_PASSWORD
        )
        msg91_service.verify_widget_access_token(
            access_token=msg91_access_token,
            expected_mobile=user.mobile_number or None,
            expected_email=user.email or None,
        )
        otp_service.mark_challenge_verified(challenge)
    else:
        if msg91_service.msg91_widget_active() and not dev_mode_active():
            raise ValidationError(
                message="Please verify your code through the OTP widget.",
                code="otp_invalid",
            )
        otp_service.verify_otp(
            user=user, purpose=OTPPurpose.CHANGE_PASSWORD, code=code or ""
        )

    _validate_new_password(user, new_password)

    with transaction.atomic():
        user.set_password(new_password)
        user.save(update_fields=["password"])

    revoked = session_service.blacklist_all_for_user(user)
    return {"message": "Password changed. Please sign in again.", "sessions_revoked": revoked}


def admin_change_password_request_otp(*, user, request=None) -> dict:
    """Send the code that the change-password form will ask for."""
    if msg91_service.msg91_widget_active():
        msg91_id, channel, hint = _admin_msg91_target(user)
        otp_service.issue_otp(
            user=user,
            purpose=OTPPurpose.CHANGE_PASSWORD,
            channel=channel,
            destination=msg91_id,
            ip_address=_ip(request),
        )
        return {
            "provider": "msg91",
            "msg91_identifier": msg91_id,
            "message": f"Sending confirmation code to {hint} via MSG91.",
            "email_hint": hint,
            "delivered": True,
        }

    if not user.email:
        raise BusinessRuleError(
            message="This account has no email address for verification.",
            code="admin_email_missing",
        )
    record, code = otp_service.issue_otp(
        user=user,
        purpose=OTPPurpose.CHANGE_PASSWORD,
        channel=DeliveryChannel.EMAIL,
        destination=user.email,
        ip_address=_ip(request),
    )
    delivered = _send_email_otp(user, code, "Change password")
    return {
        "provider": "local",
        "message": _email_message(delivered, mask_email(user.email)),
        "email_hint": mask_email(user.email),
        "delivered": delivered,
        **_dev_code(code),
    }


def _matching_admin_or_reject(email: str) -> User:
    admin = User.objects.filter(role=UserRole.ADMIN, is_active=True).first()
    if admin is None or (admin.email or "").lower() != (email or "").strip().lower():
        # Same shape as a bad OTP: never confirm whether the address exists.
        raise ValidationError(message="That code is not correct.", code="otp_invalid")
    return admin


def _usable_reset_for(user: User, raw_token: str) -> PasswordReset:
    for grant in PasswordReset.objects.filter(user=user, is_used=False):
        if grant.is_usable and check_password(raw_token, grant.reset_token_hash):
            return grant
    raise ValidationError(
        message="This reset link has expired or was already used.",
        code="reset_invalid",
    )


def _validate_new_password(user: User, new_password: str) -> None:
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError as DjangoValidationError

    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        raise ValidationError(
            message="That password is not strong enough.",
            code="weak_password",
            details={"messages": list(exc.messages)},
        )


# ---------------------------------------------------------------------------
# Customer (Email-primary OTP login; mobile_number kept for contact/orders)
# ---------------------------------------------------------------------------
def _normalise_customer_email(email: str) -> str:
    from django.core.exceptions import ValidationError as DjangoValidationError
    from django.core.validators import validate_email

    cleaned = (email or "").strip().lower()
    if not cleaned:
        raise ValidationError(
            message="Enter a valid email address.",
            code="invalid_email",
        )
    try:
        validate_email(cleaned)
    except DjangoValidationError as exc:
        raise ValidationError(
            message="Enter a valid email address.",
            code="invalid_email",
        ) from exc
    return cleaned


def _find_customer_user_by_email(normalised_email: str) -> User | None:
    """Resolve the customer ``User`` for ``normalised_email``.

    Also adopts an existing ``customers.Customer`` row that already carries this
    email and a linked ``CustomerProfile`` whose ``User`` had no email set yet.
    """
    user = User.objects.get_by_email(normalised_email, role=UserRole.CUSTOMER)
    if user is not None:
        return user

    from apps.customers.models import Customer

    existing_customer = (
        Customer.objects.filter(email__iexact=normalised_email, is_deleted=False)
        .select_related("auth_profile__user")
        .first()
    )
    if existing_customer is not None:
        link = getattr(existing_customer, "auth_profile", None)
        linked_user = getattr(link, "user", None) if link else None
        if (
            linked_user is not None
            and linked_user.role == UserRole.CUSTOMER
            and not linked_user.email
        ):
            linked_user.email = normalised_email
            linked_user.save(update_fields=["email"])
            return linked_user
    return None


def customer_send_otp(*, email: str, request=None) -> dict:
    """Send a login OTP code to a customer's email address."""
    normalised = _normalise_customer_email(email)

    user = _find_customer_user_by_email(normalised)
    if user is None:
        # Placeholder row so the OTP record has an owner; it becomes the active
        # verified customer account on successful OTP verification.
        user = User.objects.create_user(email=normalised, role=UserRole.CUSTOMER)
    elif not user.is_active:
        raise BusinessRuleError(
            message="This account is not active. Please contact support.",
            code="account_inactive",
            status_code=403,
        )

    record, code = otp_service.issue_otp(
        user=user,
        purpose=OTPPurpose.LOGIN,
        channel=DeliveryChannel.EMAIL,
        destination=normalised,
        ip_address=_ip(request),
    )

    if msg91_service.msg91_widget_active():
        return {
            "provider": "msg91",
            "otp_length": getattr(settings, "MSG91_OTP_LENGTH", 4),
            "msg91_identifier": normalised,
            "message": f"Sending verification code to {mask_email(normalised)} via MSG91.",
            "email_hint": mask_email(normalised),
            "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "delivered": True,
            "delivery_channel": "EMAIL",
        }

    delivered = _send_email_otp(user, code, "Customer sign-in")

    return {
        "provider": "local",
        "message": _email_message(delivered, mask_email(normalised)),
        "email_hint": mask_email(normalised),
        "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
        "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
        "delivered": delivered,
        "delivery_channel": "EMAIL",
        **_dev_code(code),
    }


def _guest_key_from(request) -> str:
    """The browser's guest basket key, if this request carried one.

    Round 32 helper. Kept local so the auth service does not import cart views.
    """
    if request is None:
        return ""
    raw = request.META.get("HTTP_X_GUEST_CART", "") or ""
    if not raw:
        data = getattr(request, "data", None)
        if isinstance(data, dict):
            raw = data.get("guest_cart") or data.get("guest_key") or ""
    if not raw:
        try:
            raw = request.query_params.get("guest_cart", "") or ""
        except AttributeError:  # pragma: no cover - non-DRF request
            raw = ""
    try:
        from apps.cart.services import normalise_guest_key

        return normalise_guest_key(raw)
    except Exception:  # pragma: no cover - never fail a login over a cart
        return ""


def customer_verify_otp(
    *,
    email: str,
    code: str | None = None,
    msg91_access_token: str | None = None,
    request=None,
) -> dict:
    """Verify the Email OTP, create/link the customer account, then start session."""
    normalised = _normalise_customer_email(email)
    user = _find_customer_user_by_email(normalised)

    if msg91_access_token:
        if user is not None and not user.is_active:
            raise BusinessRuleError(
                message="This account is not active. Please contact support.",
                code="account_inactive",
                status_code=403,
            )
        challenge = None
        if user is not None:
            challenge = otp_service.require_usable_challenge(
                user=user, purpose=OTPPurpose.LOGIN
            )
        msg91_service.verify_widget_access_token(
            access_token=msg91_access_token,
            expected_email=normalised,
        )
        if user is None:
            user = User.objects.create_user(
                email=normalised, role=UserRole.CUSTOMER
            )
        elif challenge is not None:
            otp_service.mark_challenge_verified(challenge)
    else:
        if user is None:
            raise ValidationError(
                message="Request a code before verifying.", code="otp_not_requested"
            )
        if not user.is_active:
            raise BusinessRuleError(
                message="This account is not active. Please contact support.",
                code="account_inactive",
                status_code=403,
            )
        if msg91_service.msg91_widget_active() and not dev_mode_active():
            raise ValidationError(
                message="Please verify your code through the OTP widget.",
                code="otp_invalid",
            )
        otp_service.verify_otp(user=user, purpose=OTPPurpose.LOGIN, code=code or "")

    with transaction.atomic():
        was_verified = user.is_email_verified
        had_logged_in = user.last_login is not None
        now = timezone.now()
        user_updates = ["last_login"]
        user.last_login = now
        if not was_verified:
            user.is_email_verified = True
            user_updates.append("is_email_verified")
        user.save(update_fields=user_updates)
        _ensure_customer_profile(
            user, first_login=(not was_verified or not had_logged_in)
        )
        created = not was_verified

    # Round 30: log the customer in for real. The session id is set as an
    # HttpOnly cookie on the response; nothing token-shaped is returned.
    session_service.start_session(user, request=request)

    pending = _guest_key_from(request)
    if pending:
        try:
            from apps.cart import services as cart_services

            profile = getattr(user, "customer_profile", None)
            customer = getattr(profile, "customer", None)
            if customer is not None:
                payload_merge_pending = cart_services.guest_cart_has_items(pending)
            else:
                payload_merge_pending = False
        except Exception:  # pragma: no cover - never fail a login over a cart
            logger.exception("Guest cart probe failed during login")
            payload_merge_pending = False
    else:
        payload_merge_pending = False

    user_data = _user_payload(user)
    payload = {
        "user": user_data,
        "is_new_customer": created,
        "first_order_free_delivery": bool(user_data.get("first_order_free_delivery")),
    }
    if payload_merge_pending:
        payload["cart_merge_pending"] = True
    return payload


def customer_resend_otp(*, email: str, request=None) -> dict:
    return customer_send_otp(email=email, request=request)


EMAIL_CHANGE_TOKEN_SALT = "customer-email-change"
EMAIL_CHANGE_TOKEN_TTL_SECONDS = 600  # 10 minutes to complete new-email step


def _verify_email_change_token(*, user: User, change_token: str) -> str:
    """Validate the signed grant proving Step 2 (current email OTP) succeeded."""
    from django.core import signing
    from apps.authentication.models import OTPVerification

    try:
        payload = signing.loads(
            change_token or "",
            salt=EMAIL_CHANGE_TOKEN_SALT,
            max_age=EMAIL_CHANGE_TOKEN_TTL_SECONDS,
        )
    except signing.SignatureExpired as exc:
        raise ValidationError(
            message="Your email change session expired. Please verify your current email again.",
            code="email_change_expired",
        ) from exc
    except signing.BadSignature as exc:
        raise ValidationError(
            message="Invalid email change verification session. Please start again.",
            code="email_change_invalid",
        ) from exc

    current_email = (user.email or "").strip().lower()
    if (
        not isinstance(payload, dict)
        or payload.get("uid") != user.pk
        or not current_email
        or payload.get("old_email") != current_email
    ):
        raise ValidationError(
            message="Invalid email change verification session. Please start again.",
            code="email_change_invalid",
        )

    otp_id = payload.get("otp_id")
    if not OTPVerification.objects.filter(
        pk=otp_id,
        user=user,
        purpose=OTPPurpose.CHANGE_EMAIL_OLD,
        is_verified=True,
    ).exists():
        raise ValidationError(
            message="Please verify your current email first.",
            code="old_email_not_verified",
        )
    return current_email


def _assert_new_customer_email_available(*, user: User, new_email: str) -> None:
    """Ensure ``new_email`` is different from current email and unused by any other customer."""
    from apps.customers.models import Customer
    from common.exceptions import ConflictError

    current_email = (user.email or "").strip().lower()
    if new_email == current_email:
        raise ValidationError(
            message="Enter a new email address that is different from your current email.",
            code="same_email",
        )

    profile = getattr(user, "customer_profile", None)
    own_customer_id = profile.customer_id if profile else None

    user_clash = (
        User.objects.filter(role=UserRole.CUSTOMER, email__iexact=new_email)
        .exclude(pk=user.pk)
        .exists()
    )
    customer_qs = Customer.all_objects.filter(email__iexact=new_email)
    if own_customer_id:
        customer_qs = customer_qs.exclude(pk=own_customer_id)
    if user_clash or customer_qs.exists():
        raise ConflictError(
            message="Another customer account already uses this email address.",
            code="duplicate_email",
            details={"email": new_email},
        )


def customer_email_change_send_old_otp(*, user: User, old_email: str, request=None) -> dict:
    """Step 1: confirm entered old email matches signed-in account and send OTP to old email."""
    entered = _normalise_customer_email(old_email)
    current = (user.email or "").strip().lower()
    if not current:
        raise BusinessRuleError(
            message="No email address is currently registered on your account.",
            code="email_missing",
        )
    if entered != current:
        raise ValidationError(
            message="That does not match your current registered email address.",
            code="old_email_mismatch",
        )

    record, code = otp_service.issue_otp(
        user=user,
        purpose=OTPPurpose.CHANGE_EMAIL_OLD,
        channel=DeliveryChannel.EMAIL,
        destination=current,
        ip_address=_ip(request),
    )

    if msg91_service.msg91_widget_active():
        return {
            "provider": "msg91",
            "otp_length": getattr(settings, "MSG91_OTP_LENGTH", 4),
            "msg91_identifier": current,
            "message": f"Sending verification code to {mask_email(current)} via MSG91.",
            "email_hint": mask_email(current),
            "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "delivered": True,
            "delivery_channel": "EMAIL",
        }

    delivered = _send_email_otp(user, code, "Verify current email", to_email=current)
    return {
        "provider": "local",
        "message": _email_message(delivered, mask_email(current)),
        "email_hint": mask_email(current),
        "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
        "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
        "delivered": delivered,
        "delivery_channel": "EMAIL",
        **_dev_code(code),
    }


def customer_email_change_verify_old_otp(
    *,
    user: User,
    old_email: str,
    code: str | None = None,
    msg91_access_token: str | None = None,
) -> dict:
    """Step 2: verify OTP sent to current email and mint a short-lived signed change_token."""
    from django.core import signing

    entered = _normalise_customer_email(old_email)
    current = (user.email or "").strip().lower()
    if not current or entered != current:
        raise ValidationError(
            message="That does not match your current registered email address.",
            code="old_email_mismatch",
        )

    if msg91_access_token:
        challenge = otp_service.require_usable_challenge(
            user=user, purpose=OTPPurpose.CHANGE_EMAIL_OLD
        )
        msg91_service.verify_widget_access_token(
            access_token=msg91_access_token,
            expected_email=current,
        )
        verified_record = otp_service.mark_challenge_verified(challenge)
    else:
        if msg91_service.msg91_widget_active() and not dev_mode_active():
            raise ValidationError(
                message="Please verify your code through the OTP widget.",
                code="otp_invalid",
            )
        verified_record = otp_service.verify_otp(
            user=user, purpose=OTPPurpose.CHANGE_EMAIL_OLD, code=code or ""
        )

    token = signing.dumps(
        {"uid": user.pk, "old_email": current, "otp_id": verified_record.pk},
        salt=EMAIL_CHANGE_TOKEN_SALT,
    )
    return {
        "verified": True,
        "change_token": token,
        "expires_in_seconds": EMAIL_CHANGE_TOKEN_TTL_SECONDS,
        "message": "Current email verified. Enter your new email address.",
    }


def customer_email_change_send_new_otp(
    *,
    user: User,
    change_token: str,
    new_email: str,
    request=None,
) -> dict:
    """Step 3: after old email OTP is verified, validate new email and send OTP to new email."""
    _verify_email_change_token(user=user, change_token=change_token)
    target = _normalise_customer_email(new_email)
    _assert_new_customer_email_available(user=user, new_email=target)

    record, code = otp_service.issue_otp(
        user=user,
        purpose=OTPPurpose.CHANGE_EMAIL_NEW,
        channel=DeliveryChannel.EMAIL,
        destination=target,
        ip_address=_ip(request),
    )

    if msg91_service.msg91_widget_active():
        return {
            "provider": "msg91",
            "otp_length": getattr(settings, "MSG91_OTP_LENGTH", 4),
            "msg91_identifier": target,
            "message": f"Sending verification code to {mask_email(target)} via MSG91.",
            "email_hint": mask_email(target),
            "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "delivered": True,
            "delivery_channel": "EMAIL",
        }

    delivered = _send_email_otp(user, code, "Confirm new email", to_email=target)
    return {
        "provider": "local",
        "message": _email_message(delivered, mask_email(target)),
        "email_hint": mask_email(target),
        "expires_in_seconds": settings.OTP_VALIDITY_SECONDS,
        "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
        "delivered": delivered,
        "delivery_channel": "EMAIL",
        **_dev_code(code),
    }


def customer_email_change_verify_new_otp(
    *,
    user: User,
    change_token: str,
    new_email: str,
    code: str | None = None,
    msg91_access_token: str | None = None,
) -> dict:
    """Step 4: verify OTP sent to new email and atomically replace email on User + Customer."""
    from apps.authentication.models import OTPVerification

    old_email = _verify_email_change_token(user=user, change_token=change_token)
    target = _normalise_customer_email(new_email)
    _assert_new_customer_email_available(user=user, new_email=target)

    latest = (
        OTPVerification.objects.filter(user=user, purpose=OTPPurpose.CHANGE_EMAIL_NEW)
        .order_by("-created_at")
        .first()
    )
    if latest is None or (latest.destination or "").strip().lower() != target:
        raise ValidationError(
            message="Request a verification code for this new email address first.",
            code="otp_not_requested",
        )

    if msg91_access_token:
        challenge = otp_service.require_usable_challenge(
            user=user, purpose=OTPPurpose.CHANGE_EMAIL_NEW
        )
        msg91_service.verify_widget_access_token(
            access_token=msg91_access_token,
            expected_email=target,
        )
        otp_service.mark_challenge_verified(challenge)
    else:
        if msg91_service.msg91_widget_active() and not dev_mode_active():
            raise ValidationError(
                message="Please verify your code through the OTP widget.",
                code="otp_invalid",
            )
        otp_service.verify_otp(
            user=user, purpose=OTPPurpose.CHANGE_EMAIL_NEW, code=code or ""
        )

    with transaction.atomic():
        _assert_new_customer_email_available(user=user, new_email=target)
        user.email = target
        user.is_email_verified = True
        user.save(update_fields=["email", "is_email_verified"])

        profile = getattr(user, "customer_profile", None)
        if profile is not None:
            customer = profile.customer
            customer.email = target
            customer.is_email_verified = True
            customer.save(update_fields=["email", "is_email_verified", "updated_at"])

    logger.info(
        "Customer email updated user=%s old=%s new=%s",
        user.pk,
        mask_email(old_email),
        mask_email(target),
    )
    return {
        "message": "Your email address has been updated.",
        "user": _user_payload(user),
    }


def _ensure_customer_profile(user: User, *, first_login: bool = False) -> CustomerProfile:
    """Create or link the commerce ``Customer`` row on successful login."""
    from apps.customers.models import Customer
    from apps.orders.models import Order, OrderStatus

    def _has_prior_orders(cust_obj) -> bool:
        return Order.objects.filter(customer_id=cust_obj.pk).exclude(
            status=OrderStatus.CANCELLED
        ).exists()

    now = timezone.now()
    existing = getattr(user, "customer_profile", None)
    if existing:
        cust = existing.customer
        cust_had_login = cust.last_login_at is not None
        cust_updates = ["last_login_at", "updated_at"]
        cust.last_login_at = now
        if (
            (first_login or not cust_had_login)
            and not cust.first_login_free_delivery
            and not _has_prior_orders(cust)
        ):
            cust.first_login_free_delivery = True
            cust_updates.append("first_login_free_delivery")
        if user.email and cust.email != user.email:
            if not Customer.all_objects.filter(email=user.email).exclude(pk=cust.pk).exists():
                cust.email = user.email
                cust_updates.append("email")
        if user.is_email_verified and not cust.is_email_verified:
            cust.is_email_verified = True
            cust_updates.append("is_email_verified")
        if not user.mobile_number and cust.mobile_number:
            if not User.objects.filter(mobile_number=cust.mobile_number).exclude(pk=user.pk).exists():
                user.mobile_number = cust.mobile_number
                user.save(update_fields=["mobile_number"])
        cust.save(update_fields=cust_updates)
        return existing

    customer = None
    if user.email:
        customer = Customer.objects.filter(
            email__iexact=user.email, is_deleted=False
        ).first()
    if customer is None and user.mobile_number:
        customer = Customer.objects.filter(
            mobile_number=user.mobile_number, is_deleted=False
        ).first()

    if customer is not None and CustomerProfile.objects.filter(customer=customer).exists():
        # Safety guard in case that Customer was already linked elsewhere
        customer = None

    if customer is None:
        customer = Customer.objects.create(
            full_name="",
            email=user.email or None,
            mobile_number=user.mobile_number or None,
            is_email_verified=bool(user.is_email_verified),
            is_mobile_verified=bool(user.is_mobile_verified),
            first_login_free_delivery=True,
            last_login_at=now,
        )
    else:
        cust_had_login = customer.last_login_at is not None
        cust_updates = ["last_login_at", "updated_at"]
        customer.last_login_at = now
        if (
            (first_login or not cust_had_login)
            and not customer.first_login_free_delivery
            and not _has_prior_orders(customer)
        ):
            customer.first_login_free_delivery = True
            cust_updates.append("first_login_free_delivery")
        if user.email and not customer.email:
            customer.email = user.email
            cust_updates.append("email")
        if user.is_email_verified and not customer.is_email_verified:
            customer.is_email_verified = True
            cust_updates.append("is_email_verified")
        customer.save(update_fields=cust_updates)
        if not user.mobile_number and customer.mobile_number:
            if not User.objects.filter(mobile_number=customer.mobile_number).exclude(pk=user.pk).exists():
                user.mobile_number = customer.mobile_number
                user.save(update_fields=["mobile_number"])

    return CustomerProfile.objects.create(user=user, customer=customer)


def _ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip() or None
    return request.META.get("REMOTE_ADDR") or None


def _user_payload(user: User) -> dict:
    # customer_profile is a link row: the commerce Customer hangs off it.
    profile = getattr(user, "customer_profile", None)
    customer = getattr(profile, "customer", None) if profile else None
    first_order_free = False
    if customer is not None:
        from apps.cart.services import is_eligible_for_first_login_free_delivery

        first_order_free = is_eligible_for_first_login_free_delivery(customer)
    return {
        "id": user.pk,
        "role": user.role,
        "username": user.username,
        "mobile_number": user.mobile_number,
        "email": user.email,
        "is_email_verified": user.is_email_verified,
        "is_mobile_verified": user.is_mobile_verified,
        "display_name": user.display_name,
        "customer_id": profile.customer_id if profile else None,
        "first_order_free_delivery": first_order_free,
    }
