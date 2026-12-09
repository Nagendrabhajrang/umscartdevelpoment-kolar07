"""Input validation for the authentication endpoints.

Serializers validate shape and format only. Business rules live in the service
layer so they can be reused by the management commands and the tests.
"""

from rest_framework import serializers

OTP_FIELD_HELP = "The 4- to 6-digit verification code that was sent to you."


class AdminLoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})


class OTPCodeSerializer(serializers.Serializer):
    code = serializers.RegexField(
        regex=r"^\d{4,6}$",
        max_length=6,
        required=False,
        error_messages={"invalid": "Enter a valid 4- to 6-digit code."},
        help_text=OTP_FIELD_HELP,
    )
    msg91_access_token = serializers.CharField(
        max_length=4096,
        required=False,
        help_text="Verified MSG91 widget access token.",
    )

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("msg91_access_token"):
            raise serializers.ValidationError({"code": "Enter the verification code."})
        return attrs


class AdminForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class AdminVerifyResetOTPSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    code = serializers.RegexField(regex=r"^\d{4,6}$", max_length=6, required=False)
    msg91_access_token = serializers.CharField(max_length=4096, required=False)

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("msg91_access_token"):
            raise serializers.ValidationError({"code": "Enter the verification code."})
        return attrs


class AdminResetPasswordSerializer(serializers.Serializer):
    reset_token = serializers.CharField(max_length=256)
    new_password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})
    confirm_password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "The two passwords do not match."}
            )
        return attrs


class AdminChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})
    code = serializers.RegexField(regex=r"^\d{4,6}$", max_length=6, required=False)
    msg91_access_token = serializers.CharField(max_length=4096, required=False)
    new_password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})
    confirm_password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("msg91_access_token"):
            raise serializers.ValidationError({"code": "Enter the verification code."})
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "The two passwords do not match."}
            )
        return attrs


class CustomerEmailOTPSerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
        help_text="Customer email address (primary login identity).",
    )


class CustomerVerifyOTPSerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
        help_text="Customer email address (primary login identity).",
    )
    code = serializers.RegexField(
        regex=r"^\d{4,6}$",
        max_length=6,
        required=False,
        help_text=OTP_FIELD_HELP,
    )
    msg91_access_token = serializers.CharField(
        max_length=4096,
        required=False,
        help_text="Verified MSG91 widget access token.",
    )

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("msg91_access_token"):
            raise serializers.ValidationError({"code": "Enter the verification code."})
        return attrs


class CustomerEmailChangeOldRequestSerializer(serializers.Serializer):
    old_email = serializers.EmailField(max_length=254)


class CustomerEmailChangeOldVerifySerializer(serializers.Serializer):
    old_email = serializers.EmailField(max_length=254)
    code = serializers.RegexField(
        regex=r"^\d{4,6}$",
        max_length=6,
        required=False,
        help_text=OTP_FIELD_HELP,
    )
    msg91_access_token = serializers.CharField(max_length=4096, required=False)

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("msg91_access_token"):
            raise serializers.ValidationError({"code": "Enter the verification code."})
        return attrs


class CustomerEmailChangeNewRequestSerializer(serializers.Serializer):
    change_token = serializers.CharField(max_length=1024)
    new_email = serializers.EmailField(max_length=254)


class CustomerEmailChangeNewVerifySerializer(serializers.Serializer):
    change_token = serializers.CharField(max_length=1024)
    new_email = serializers.EmailField(max_length=254)
    code = serializers.RegexField(
        regex=r"^\d{4,6}$",
        max_length=6,
        required=False,
        help_text=OTP_FIELD_HELP,
    )
    msg91_access_token = serializers.CharField(max_length=4096, required=False)

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("msg91_access_token"):
            raise serializers.ValidationError({"code": "Enter the verification code."})
        return attrs


class RefreshTokenSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class CustomerProfileSerializer(serializers.Serializer):
    """Profile fields a customer owns. Primary login identity (email) stays read-only."""

    # `display_name` is what the read payload calls this field, so accept the
    # same spelling on write instead of making callers translate.
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    display_name = serializers.CharField(
        max_length=150, required=False, allow_blank=True, write_only=True
    )
    mobile_number = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )

    def validate_mobile_number(self, value):
        if value is None or not str(value).strip():
            return None
        from common.validators import canonical_mobile, is_indian_mobile

        raw = str(value).strip()
        if not is_indian_mobile(raw):
            raise serializers.ValidationError("Enter a valid 10-digit Indian mobile number.")
        return canonical_mobile(raw)

    def validate(self, attrs):
        alias = attrs.pop("display_name", None)
        if alias is not None and "full_name" not in attrs:
            attrs["full_name"] = alias
        return attrs
