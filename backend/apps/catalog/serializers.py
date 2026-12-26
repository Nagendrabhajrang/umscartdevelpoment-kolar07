"""Serializers for the catalog app."""

import json
from decimal import Decimal, InvalidOperation

from rest_framework import serializers

from apps.catalog.models import Category, Product, ProductImage, ProductVariant, UnitType
from apps.catalog.weight_options import WEIGHT_PRESET_LABELS, fill_missing_weight_prices
from common.validators import validate_image_file


class RelativeImageField(serializers.ImageField):
    """An image field that prints a relative path (/media/...).

    The stock field prints an absolute URL built from the request host
    (http://127.0.0.1:8000/media/...). Behind the storefront proxy or a preview
    domain the browser cannot reach that host, so category pictures never
    loaded. Products and banners already return relative paths; this does the
    same for categories. Uploads work exactly as before.
    """

    def to_representation(self, value):
        if not value:
            return None
        try:
            return value.url
        except ValueError:
            return None


class CategoryChildSerializer(serializers.ModelSerializer):
    image = RelativeImageField(read_only=True)
    product_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = (
            "id", "uid", "name", "slug", "description", "image", "icon_name",
            "display_order", "is_featured", "is_active", "product_count",
            "child_count", "created_at", "updated_at",
        )
        read_only_fields = fields

    def get_product_count(self, obj) -> int:
        return getattr(obj, "products_total", obj.product_count)

    def get_child_count(self, obj) -> int:
        return getattr(obj, "children_total", obj.children.count())


class CategorySerializer(serializers.ModelSerializer):
    """Read serializer for categories, including nested children."""

    children = CategoryChildSerializer(many=True, read_only=True)
    image = RelativeImageField(required=False, allow_null=True)
    parent_name = serializers.CharField(source="parent.name", read_only=True, allow_null=True)
    product_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()
    full_path = serializers.CharField(read_only=True)

    class Meta:
        model = Category
        fields = (
            "id", "uid", "name", "slug", "parent", "parent_name", "full_path",
            "description", "image", "icon_name", "display_order", "is_featured",
            "is_active", "product_count", "child_count", "children",
            "created_at", "updated_at",
        )
        read_only_fields = ("id", "uid", "slug", "children", "created_at", "updated_at")

    def get_product_count(self, obj) -> int:
        return getattr(obj, "products_total", obj.product_count)

    def get_child_count(self, obj) -> int:
        return getattr(obj, "children_total", obj.children.count())


class CategoryWriteSerializer(serializers.ModelSerializer):
    parent = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Category
        fields = (
            "id", "name", "slug", "parent", "description", "image", "icon_name",
            "display_order", "is_featured", "is_active",
        )
        read_only_fields = ("id", "slug")
        # The UniqueTogetherValidator would raise a 400 before validate() runs;
        # we remove it and enforce uniqueness ourselves so duplicates get a
        # meaningful 409 Conflict with an error code.
        validators = []

    def validate_name(self, value):
        value = (value or "").strip()
        if len(value) < 2:
            raise serializers.ValidationError("Category name must be at least 2 characters.")
        return value

    def validate_image(self, value):
        validate_image_file(value)
        return value

    def validate_parent(self, value):
        if value is None:
            return value
        if value.parent_id is not None:
            raise serializers.ValidationError(
                "Categories support a maximum depth of two levels "
                "(a parent cannot itself have a parent)."
            )
        if self.instance and value.pk == self.instance.pk:
            raise serializers.ValidationError("A category cannot be its own parent.")
        return value

    def validate(self, attrs):
        # NOTE: ``parent`` is popped by DRF before validate() runs, so read the
        # raw payload as the source of truth for the uniqueness pre-check.
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        if "parent" not in attrs and "parent" in getattr(self, "initial_data", {}):
            parent_id = self.initial_data.get("parent")
            parent = Category.objects.filter(pk=parent_id).first() if parent_id else None
        name = attrs.get("name", getattr(self.instance, "name", None))
        if name:
            queryset = Category.objects.filter(parent=parent, name__iexact=name)
            if self.instance:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                from common.exceptions import ConflictError

                raise ConflictError(
                    message="A category with this name already exists under the same parent.",
                    code="duplicate_category",
                    details={"name": name, "parent": parent.id if parent else None},
                )
        if self.instance is None and not attrs.get("image"):
            raise serializers.ValidationError({"image": "A category image is required."})
        return attrs


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = (
            "id", "uid", "product", "image", "alt_text", "display_order",
            "is_primary", "created_at", "updated_at",
        )
        read_only_fields = ("id", "uid", "created_at", "updated_at")
        # ``product`` is implied by the nested URL
        # (/products/{id}/images/); the standalone product-images endpoint
        # validates it explicitly in its own view set.
        extra_kwargs = {"product": {"required": False}}

    def validate_image(self, value):
        validate_image_file(value)
        return value


class ProductVariantSerializer(serializers.ModelSerializer):
    """A product quantity option as shown on the product page."""

    in_stock = serializers.BooleanField(read_only=True)
    discount_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, read_only=True
    )

    class Meta:
        model = ProductVariant
        fields = (
            "id", "uid", "product", "label", "option_type", "mrp", "selling_price", "stock",
            "in_stock", "discount_percent", "display_order",
            "created_at", "updated_at",
        )
        read_only_fields = fields


class ProductVariantWriteSerializer(serializers.ModelSerializer):
    """Create / update a quantity option from the admin console."""

    class Meta:
        model = ProductVariant
        fields = (
            "product", "label", "mrp", "selling_price", "stock", "display_order",
        )

    def validate_label(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Quantity label is required.")
        if len(value) > 60:
            raise serializers.ValidationError("Label must be 60 characters or fewer.")
        return value

    def validate(self, attrs):
        mrp = attrs.get("mrp", getattr(self.instance, "mrp", None))
        selling_price = attrs.get(
            "selling_price", getattr(self.instance, "selling_price", None)
        )
        if mrp is not None and selling_price is not None and selling_price > mrp:
            raise serializers.ValidationError(
                {"selling_price": "Selling price cannot be greater than MRP."}
            )

        product = attrs.get("product", getattr(self.instance, "product", None))
        label = attrs.get("label", getattr(self.instance, "label", None))
        if product is not None and label:
            # Standard quantity options and preset weights may share a visible
            # label; each type still has its own duplicate-label rule.
            option_type = getattr(
                self.instance, "option_type", ProductVariant.OptionType.STANDARD
            )
            duplicates = ProductVariant.objects.filter(
                product=product,
                label__iexact=label.strip(),
                option_type=option_type,
            )
            if self.instance:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                from common.exceptions import ConflictError

                raise ConflictError(
                    message=f"A '{label}' option already exists for this product.",
                    code="duplicate_variant_label",
                    details={"label": label},
                )
        return attrs


class ProductListSerializer(serializers.ModelSerializer):
    """Compact representation used on listing endpoints."""

    category_name = serializers.CharField(source="category.name", read_only=True)
    parent_category = serializers.CharField(
        source="category.parent.name", read_only=True, allow_null=True
    )
    image_url = serializers.SerializerMethodField()
    unit_label = serializers.CharField(read_only=True)
    discount_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, read_only=True
    )
    available_quantity = serializers.IntegerField(read_only=True)
    in_stock = serializers.BooleanField(read_only=True)
    primary_image = serializers.SerializerMethodField()
    has_variants = serializers.BooleanField(read_only=True)

    class Meta:
        model = Product
        fields = (
            "id", "uid", "name", "slug", "sku", "brand", "category", "category_name",
            "parent_category", "unit_type", "unit_value", "unit_label", "mrp",
            "selling_price", "discount_percent", "image_url", "primary_image",
            "is_vegetarian", "status", "is_featured", "weight_options_enabled",
            "available_quantity", "in_stock", "has_variants", "created_at", "updated_at",
        )
        read_only_fields = fields

    def get_image_url(self, obj) -> str | None:
        request = self.context.get("request")
        if not obj.image:
            return None
        try:
            url = obj.image.url
        except ValueError:
            return None
        # Relative, not absolute: the storefront proxies /media to the API, so a
        # path works on any host. build_absolute_uri() baked in the request host
        # (http://127.0.0.1:8000/...), which the browser cannot reach when the
        # page is served from a preview domain - the image then never loads.
        return url

    def get_primary_image(self, obj) -> str | None:
        images = list(obj.images.all())
        primary = next((img for img in images if img.is_primary), images[0] if images else None)
        if primary is None:
            return None
        request = self.context.get("request")
        try:
            url = primary.image.url
        except ValueError:
            return None
        return url


class ProductDetailSerializer(ProductListSerializer):
    images = ProductImageSerializer(many=True, read_only=True)
    variants = ProductVariantSerializer(source="visible_variants", many=True, read_only=True)
    category_detail = CategoryChildSerializer(source="category", read_only=True)
    discount_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )
    max_order_quantity = serializers.IntegerField(read_only=True)
    tax_percent = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)

    class Meta(ProductListSerializer.Meta):
        fields = ProductListSerializer.Meta.fields + (
            "description", "short_description", "barcode", "tax_percent",
            "max_order_quantity", "discount_amount", "images", "category_detail",
            "display_order", "variants",
        )
        read_only_fields = fields


class ProductWriteSerializer(serializers.ModelSerializer):
    """Create / update serializer for products."""

    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.all())
    unit_type = serializers.ChoiceField(choices=UnitType.choices, required=False)
    # JSONField also accepts a JSON-encoded string, which is needed when the
    # admin sends the list together with a multipart product-image upload.
    weight_options = serializers.JSONField(required=False, write_only=True)

    class Meta:
        model = Product
        fields = (
            "id", "name", "slug", "sku", "barcode", "category", "brand",
            "description", "short_description", "unit_type", "unit_value", "mrp",
            "selling_price", "image", "is_vegetarian", "tax_percent",
            "max_order_quantity", "weight_options_enabled", "weight_options",
            "status", "is_featured", "display_order",
        )
        read_only_fields = ("id", "slug")
        extra_kwargs = {
            # Uniqueness is checked in validate() so duplicates return 409.
            "sku": {"required": False, "allow_blank": True, "validators": []},
            "barcode": {"required": False, "allow_blank": True, "validators": []},
        }

    def validate_weight_options(self, value):
        """Validate the admin's preset-weight rows before they reach the DB."""
        if value is None:
            return None
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, json.JSONDecodeError):
                raise serializers.ValidationError("Weight options must be a valid JSON list.")
        if not isinstance(value, list):
            raise serializers.ValidationError("Weight options must be a list.")

        value = fill_missing_weight_prices(value)
        cleaned = []
        seen = set()
        for index, row in enumerate(value):
            prefix = f"Weight option {index + 1}"
            if not isinstance(row, dict):
                raise serializers.ValidationError(f"{prefix} must be an object.")
            label = str(row.get("label", "")).strip()
            if label not in WEIGHT_PRESET_LABELS:
                raise serializers.ValidationError(
                    f"{prefix} has an unsupported weight. Choose a preset from 50 g to 50 kg."
                )
            if label in seen:
                raise serializers.ValidationError(f"{label} is selected more than once.")
            seen.add(label)

            try:
                mrp = Decimal(str(row.get("mrp", "")))
                selling_price = Decimal(str(row.get("selling_price", "")))
            except (InvalidOperation, TypeError, ValueError):
                raise serializers.ValidationError(
                    f"{prefix} needs a valid MRP and selling price."
                )
            if not mrp.is_finite() or not selling_price.is_finite():
                raise serializers.ValidationError(f"{prefix} prices must be valid numbers.")
            if mrp < 0 or selling_price < 0:
                raise serializers.ValidationError(f"{prefix} prices cannot be negative.")
            if selling_price > mrp:
                raise serializers.ValidationError(
                    f"{prefix}: selling price cannot be greater than MRP."
                )

            try:
                raw_stock = row.get("stock", 0)
                if isinstance(raw_stock, bool):
                    raise ValueError
                stock_decimal = Decimal(str(raw_stock))
                if (
                    not stock_decimal.is_finite()
                    or stock_decimal < 0
                    or stock_decimal != stock_decimal.to_integral_value()
                ):
                    raise ValueError
                stock = int(stock_decimal)
            except (InvalidOperation, TypeError, ValueError):
                raise serializers.ValidationError(
                    f"{prefix} stock must be a whole number of zero or more."
                )

            cleaned.append(
                {
                    "label": label,
                    "mrp": mrp,
                    "selling_price": selling_price,
                    "stock": stock,
                }
            )
        return cleaned

    def validate_name(self, value):
        value = (value or "").strip()
        if len(value) < 2:
            raise serializers.ValidationError("Product name must be at least 2 characters.")
        return value

    def validate(self, attrs):
        mrp = attrs.get("mrp", getattr(self.instance, "mrp", None))
        selling_price = attrs.get(
            "selling_price", getattr(self.instance, "selling_price", None)
        )
        if mrp is not None and selling_price is not None and selling_price > mrp:
            raise serializers.ValidationError(
                {"selling_price": "Selling price cannot be greater than MRP."}
            )

        sku = attrs.get("sku")
        if sku:
            queryset = Product.all_objects.filter(sku__iexact=sku)
            if self.instance:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                from common.exceptions import ConflictError

                raise ConflictError(
                    message="A product with this SKU already exists.",
                    code="duplicate_sku",
                    details={"sku": sku},
                )

        barcode = attrs.get("barcode")
        if barcode:
            queryset = Product.all_objects.filter(barcode=barcode).exclude(
                barcode=""
            )
            if self.instance:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                from common.exceptions import ConflictError

                raise ConflictError(
                    message="A product with this barcode already exists.",
                    code="duplicate_barcode",
                    details={"barcode": barcode},
                )
        if self.instance is None and not attrs.get("image"):
            raise serializers.ValidationError({"image": "A product image is required."})
        return attrs

    def validate_image(self, value):
        validate_image_file(value)
        return value


class ProductStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Product.Status.choices)


class CategoryTreeSerializer(serializers.Serializer):
    """Read-only serializer for the category tree endpoint."""

    id = serializers.IntegerField()
    uid = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    icon_name = serializers.CharField()
    image = RelativeImageField(allow_null=True)
    is_featured = serializers.BooleanField()
    display_order = serializers.IntegerField()
    children = serializers.ListField(child=serializers.DictField())
