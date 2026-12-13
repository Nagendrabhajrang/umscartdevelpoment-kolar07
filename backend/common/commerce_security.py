"""Production-only guards for sensitive commerce endpoints.

These guards are one layer of hardening, not a complete security review.
"""
from django.conf import settings
from rest_framework.permissions import BasePermission


def security_enabled():
    return getattr(settings, "ENFORCE_COMMERCE_ACCESS", False)


def is_admin(user):
    return bool(user and user.is_authenticated and user.is_active and user.role == "ADMIN")


def customer_id(user):
    if not user or not user.is_authenticated or not user.is_active or user.role != "CUSTOMER":
        return None
    return getattr(getattr(user, "customer_profile", None), "customer_id", None)


class AdminOrOwnedCommerce(BasePermission):
    """Admin by default; customer access requires a named action and ownership."""

    message = "You do not have permission to access this resource."

    def has_permission(self, request, view):
        if not security_enabled():
            return True
        if is_admin(request.user):
            return True
        allowed = getattr(view, "customer_actions", ())
        action = getattr(view, "action", request.method.lower())
        return customer_id(request.user) is not None and action in allowed

    def has_object_permission(self, request, view, obj):
        if not security_enabled() or is_admin(request.user):
            return True
        owner = customer_id(request.user)
        return owner is not None and getattr(obj, "customer_id", None) == owner


class ProductionDefaultPermission(BasePermission):
    """Deny unclassified DRF endpoints; explicitly allow public storefront operations."""

    message = "You do not have permission to access this resource."

    def has_permission(self, request, view):
        if is_admin(request.user):
            return True
        module = type(view).__module__
        name = type(view).__name__
        action = getattr(view, "action", None)
        method = request.method
        if module == "apps.catalog.views":
            return method in ("GET", "HEAD", "OPTIONS")
        if module == "apps.cart.views":
            return name in {"MyCartView", "CartItemCollectionView", "CartItemDetailView",
                            "CartItemIncrementView", "CartItemDecrementView", "CartSummaryView", "CartCouponView", "CartMergeView"}
        if module == "apps.orders.views":
            # Guest checkout and lookup currently rely on weak/unverified identity.
            # Keep them closed in production until redesigned and tested.
            return name == "CheckoutPreviewView"
        if module == "apps.banners.views":
            return name == "BannerViewSet" and action in {"live", "click"}
        if module == "apps.promotions.views":
            return (name == "PromotionViewSet" and action == "active_offers") or (name == "CouponViewSet" and action in {"validate_coupon", "available"})
        if module == "apps.store_settings.views":
            return (name in {"StoreSettingsView", "DeliverySlabViewSet", "StoreHolidayViewSet"} and method in ("GET", "HEAD", "OPTIONS")) or (name == "DeliveryQuoteView" and method == "POST")
        return False
