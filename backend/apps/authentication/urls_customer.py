from django.urls import path

from apps.authentication import views

app_name = "auth_customer"

urlpatterns = [
    path("send-otp/", views.CustomerSendOTPView.as_view(), name="send-otp"),
    path("verify-otp/", views.CustomerVerifyOTPView.as_view(), name="verify-otp"),
    path("resend-otp/", views.CustomerResendOTPView.as_view(), name="resend-otp"),
    path("profile/", views.CustomerProfileView.as_view(), name="profile"),
    path("profile/update/", views.CustomerProfileView.as_view(), name="profile-update"),
    path(
        "email-change/send-old-otp/",
        views.CustomerEmailChangeSendOldOTPView.as_view(),
        name="email-change-send-old-otp",
    ),
    path(
        "email-change/verify-old-otp/",
        views.CustomerEmailChangeVerifyOldOTPView.as_view(),
        name="email-change-verify-old-otp",
    ),
    path(
        "email-change/send-new-otp/",
        views.CustomerEmailChangeSendNewOTPView.as_view(),
        name="email-change-send-new-otp",
    ),
    path(
        "email-change/verify-new-otp/",
        views.CustomerEmailChangeVerifyNewOTPView.as_view(),
        name="email-change-verify-new-otp",
    ),
    path("logout/", views.LogoutView.as_view(), name="logout"),
]
