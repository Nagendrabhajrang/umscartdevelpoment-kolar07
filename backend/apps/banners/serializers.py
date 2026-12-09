"""Serializers for banners."""

from datetime import datetime, time

from django.utils import timezone
from rest_framework import serializers

from apps.banners.models import Banner, BannerPlacement
from common.validators import validate_image_file


def _coerce_banner_end_of_day(raw_value, parsed_dt):
    if parsed_dt is None:
        return None
    if isinstance(raw_value, str) and len(raw_value.strip()) == 10:
        local_date = parsed_dt.date()
        eod = datetime.combine(local_date, time(23, 59, 59))
        if timezone.is_aware(parsed_dt):
            return timezone.make_aware(eod, timezone.get_current_timezone())
        return eod
    return parsed_dt


class BannerSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    mobile_image_url = serializers.SerializerMethodField()
    placement_display = serializers.CharField(source="get_placement_display", read_only=True)
    resolved_link = serializers.CharField(read_only=True)
    is_live = serializers.BooleanField(read_only=True)

    class Meta:
        model = Banner
        fields = (
            "id", "uid", "title", "subtitle", "image", "image_url", "mobile_image",
            "mobile_image_url", "alt_text", "placement", "placement_display",
            "link_type", "link_url", "linked_product", "linked_category",
            "linked_coupon_code", "resolved_link", "display_order", "is_active",
            "is_live", "start_date", "end_date", "click_count", "view_count",
            "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "uid", "click_count", "view_count", "created_at", "updated_at",
        )

    def _absolute(self, field):
        if not field:
            return None
        request = self.context.get("request")
        try:
            url = field.url
        except ValueError:
            return None
        return url  # relative: /media is proxied by the frontend

    def get_image_url(self, obj) -> str | None:
        return self._absolute(obj.image)

    def get_mobile_image_url(self, obj) -> str | None:
        return self._absolute(obj.mobile_image)


class BannerWriteSerializer(serializers.ModelSerializer):
    placement = serializers.ChoiceField(choices=BannerPlacement.choices, required=False)

    class Meta:
        model = Banner
        fields = (
            "title", "subtitle", "image", "mobile_image", "alt_text", "placement",
            "link_type", "link_url", "linked_product", "linked_category",
            "linked_coupon_code", "display_order", "is_active", "start_date", "end_date",
        )

    def validate_image(self, value):
        validate_image_file(value)
        return value

    def validate_mobile_image(self, value):
        validate_image_file(value)
        return value

    def validate(self, attrs):
        # DRF multipart HTML-form parsing coerces an omitted BooleanField to False;
        # preserve True default on create (and existing value on partial update)
        # when the caller did not include ``is_active`` in the payload.
        if hasattr(self, "initial_data") and "is_active" not in self.initial_data:
            attrs["is_active"] = (
                self.instance.is_active if self.instance is not None else True
            )

        raw_end = self.initial_data.get("end_date") if hasattr(self, "initial_data") else None
        if "end_date" in attrs and attrs["end_date"] is not None:
            attrs["end_date"] = _coerce_banner_end_of_day(raw_end, attrs["end_date"])

        link_type = attrs.get("link_type", getattr(self.instance, "link_type", "none"))
        if "link_type" in attrs:
            if link_type != "url":
                attrs["link_url"] = ""
            if link_type != "product":
                attrs["linked_product"] = None
            if link_type != "category":
                attrs["linked_category"] = None
            if link_type != "coupon":
                attrs["linked_coupon_code"] = ""

        link_url = attrs.get("link_url", getattr(self.instance, "link_url", ""))

        if link_type == "url" and not link_url:
            raise serializers.ValidationError(
                {"link_url": "A link URL is required when link_type is 'url'."}
            )
        if link_type == "product" and not attrs.get(
            "linked_product", getattr(self.instance, "linked_product", None)
        ):
            raise serializers.ValidationError(
                {"linked_product": "Select a product when link_type is 'product'."}
            )
        if link_type == "category" and not attrs.get(
            "linked_category", getattr(self.instance, "linked_category", None)
        ):
            raise serializers.ValidationError(
                {"linked_category": "Select a category when link_type is 'category'."}
            )
        if link_type == "coupon" and not attrs.get(
            "linked_coupon_code", getattr(self.instance, "linked_coupon_code", "")
        ):
            raise serializers.ValidationError(
                {"linked_coupon_code": "Enter a coupon code when link_type is 'coupon'."}
            )

        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end <= start:
            raise serializers.ValidationError(
                {"end_date": "End date must be after the start date."}
            )
        return attrs


class BannerToggleSerializer(serializers.Serializer):
    is_active = serializers.BooleanField(required=False)


class BannerTrackSerializer(serializers.Serializer):
    event = serializers.ChoiceField(choices=[("view", "View"), ("click", "Click")])

    class Meta:
        ref_name = "BannerTrack"
