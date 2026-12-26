"""Business logic for categories, products and product images."""

import logging

from django.db import IntegrityError, transaction

from apps.catalog.models import Category, Product, ProductImage
from common.exceptions import (
    BusinessRuleError,
    ConflictError,
    ResourceNotFoundError,
)
from common.utils import unique_slug

logger = logging.getLogger("apps.catalog")


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
@transaction.atomic
def create_category(*, name, parent=None, description="", icon_name="",
                    display_order=0, is_active=True, is_featured=False, image=None,
                    slug=None) -> Category:
    if parent and parent.parent_id is not None:
        raise BusinessRuleError(
            message="Categories support a maximum depth of two levels "
                    "(parent category -> child category).",
            code="category_depth_exceeded",
        )
    if Category.objects.filter(parent=parent, name__iexact=name.strip()).exists():
        raise ConflictError(
            message="A category with this name already exists under the same parent.",
            code="duplicate_category",
            details={"name": name, "parent": parent.id if parent else None},
        )

    category = Category(
        name=name.strip(),
        parent=parent,
        description=description or "",
        icon_name=icon_name or "",
        display_order=display_order,
        is_active=is_active,
        is_featured=is_featured,
        image=image,
        slug=slug or unique_slug(Category, name),
    )
    category.full_clean(exclude=["uid", "created_at", "updated_at"])
    try:
        category.save()
    except IntegrityError as exc:
        raise ConflictError(
            message="A category with this name/slug already exists.",
            code="duplicate_category",
        ) from exc
    logger.info("Category created id=%s name=%s", category.id, category.name)
    return category


@transaction.atomic
def update_category(category: Category, **data) -> Category:
    parent = data.pop("parent", None)
    if "parent" in data or parent is not None:
        if parent is not None:
            if parent.pk == category.pk:
                raise BusinessRuleError(
                    message="A category cannot be its own parent.",
                    code="invalid_category_parent",
                )
            if parent.parent_id is not None:
                raise BusinessRuleError(
                    message="Categories support a maximum depth of two levels.",
                    code="category_depth_exceeded",
                )
            if category.children.exists():
                raise BusinessRuleError(
                    message="A parent category with children cannot be nested "
                            "under another category.",
                    code="category_has_children",
                )
        category.parent = parent

    for field, value in data.items():
        setattr(category, field, value)
    if "name" in data and not category.slug:
        category.slug = unique_slug(Category, category.name)

    category.full_clean(exclude=["uid", "created_at", "updated_at"])
    category.save()
    logger.info("Category updated id=%s", category.id)
    return category


@transaction.atomic
def delete_category(category: Category) -> None:
    """Remove a category tree while retaining archived products and order history."""
    from django.utils import timezone
    from apps.banners.models import Banner
    from apps.promotions.models import Promotion

    # PostgreSQL row locks prevent new foreign-key references during deletion.
    root = Category.objects.select_for_update().get(pk=category.pk)
    levels = [[root.pk]]
    seen = {root.pk}
    while True:
        children = list(Category.objects.select_for_update().filter(
            parent_id__in=levels[-1]
        ).exclude(pk__in=seen).order_by("pk").values_list("pk", flat=True))
        if not children:
            break
        seen.update(children)
        levels.append(children)

    products = Product.all_objects.filter(category_id__in=seen)
    product_ids = list(products.values_list("pk", flat=True))
    now = timezone.now()
    Product.objects.filter(pk__in=product_ids).update(is_deleted=True, deleted_at=now, updated_at=now)
    products.update(category=None, updated_at=now)

    # Clear category links together with link_type to satisfy the DB constraint.
    Banner.objects.filter(linked_category_id__in=seen).update(
        is_active=False, link_type="none", linked_category=None, updated_at=now
    )
    Banner.objects.filter(linked_product_id__in=product_ids).update(is_active=False, updated_at=now)
    # Retain coupon redemptions while disabling and detaching promotions.
    Promotion.objects.filter(category_id__in=seen).update(
        category=None, applies_to="products", is_active=False, updated_at=now
    )
    for level in reversed(levels):
        for category_id in level:
            Category.objects.get(pk=category_id).delete()
    logger.info("Category tree deleted root=%s categories=%s products_archived=%s", root.pk, len(seen), len(product_ids))


def get_category_or_404(identifier) -> Category:
    from apps.catalog.selectors import get_category

    category = get_category(identifier)
    if category is None:
        raise ResourceNotFoundError(
            message=f"Category '{identifier}' was not found.", code="category_not_found"
        )
    return category


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
def sync_weight_options(product, options) -> None:
    """Create/update preset weights without touching standard options.

    Only rows marked as ``option_type='weight'`` are removed when an admin
    unticks a preset. Existing standard quantity options, including one with
    the same label, are updated in place or left alone as appropriate.
    """
    from apps.catalog.models import ProductVariant

    kept_weight_ids = []
    for index, option in enumerate(options or []):
        label = option["label"]
        variant = ProductVariant.objects.filter(
            product=product,
            label__iexact=label,
            option_type=ProductVariant.OptionType.WEIGHT,
        ).first()
        values = {
            "mrp": option["mrp"],
            "selling_price": option["selling_price"],
            "stock": option["stock"],
            "display_order": index,
        }
        if variant is None:
            variant = ProductVariant.objects.create(
                product=product,
                label=label,
                option_type=ProductVariant.OptionType.WEIGHT,
                **values,
            )
        else:
            for field, value in values.items():
                setattr(variant, field, value)
            variant.save(update_fields=[*values.keys(), "updated_at"])
        kept_weight_ids.append(variant.pk)

    ProductVariant.objects.filter(
        product=product, option_type=ProductVariant.OptionType.WEIGHT
    ).exclude(pk__in=kept_weight_ids).delete()

    # The admin update view loads the product with variants prefetched. Do not
    # let that old cache make the immediate PATCH response return stale prices.
    prefetched = getattr(product, "_prefetched_objects_cache", None)
    if prefetched is not None:
        prefetched.pop("variants", None)


@transaction.atomic
def create_product(*, name, category, mrp, selling_price, sku=None, barcode="",
                   brand="", description="", short_description="", unit_type="piece",
                   unit_value=1, image=None, is_vegetarian=True, tax_percent=0,
                   max_order_quantity=20, status="active", is_featured=False,
                   display_order=0, slug=None, initial_quantity=0,
                   weight_options=None, weight_options_enabled=False) -> Product:
    from apps.inventory.services import set_initial_stock

    if selling_price > mrp:
        raise BusinessRuleError(
            message="Selling price cannot be greater than MRP.",
            code="invalid_price",
            details={"mrp": str(mrp), "selling_price": str(selling_price)},
        )
    if sku and Product.all_objects.filter(sku__iexact=sku).exists():
        raise ConflictError(
            message="A product with this SKU already exists.",
            code="duplicate_sku",
            details={"sku": sku},
        )

    product = Product(
        name=name.strip(),
        category=category,
        mrp=mrp,
        selling_price=selling_price,
        sku=sku or "",
        barcode=barcode or "",
        brand=brand or "",
        description=description or "",
        short_description=short_description or "",
        unit_type=unit_type,
        unit_value=unit_value,
        image=image,
        is_vegetarian=is_vegetarian,
        tax_percent=tax_percent,
        max_order_quantity=max_order_quantity,
        weight_options_enabled=weight_options_enabled,
        status=status,
        is_featured=is_featured,
        display_order=display_order,
        slug=slug or unique_slug(Product, name, max_length=200),
    )
    if not product.sku:
        product.sku = product._generate_sku()
    product.full_clean(exclude=["uid", "created_at", "updated_at"])
    try:
        product.save()
    except IntegrityError as exc:
        raise ConflictError(
            message="A product with this name/slug/SKU already exists.",
            code="duplicate_product",
        ) from exc

    # Every product gets its inventory row immediately so stock lookups never
    # need to handle a missing relation.
    set_initial_stock(product, quantity=initial_quantity or 0)
    if product.weight_options_enabled and weight_options is not None:
        sync_weight_options(product, weight_options)

    logger.info("Product created id=%s sku=%s", product.id, product.sku)
    return product


@transaction.atomic
def update_product(product: Product, **data) -> Product:
    weight_options = data.pop("weight_options", None)
    mrp = data.get("mrp", product.mrp)
    selling_price = data.get("selling_price", product.selling_price)
    if selling_price > mrp:
        raise BusinessRuleError(
            message="Selling price cannot be greater than MRP.",
            code="invalid_price",
            details={"mrp": str(mrp), "selling_price": str(selling_price)},
        )

    new_sku = data.get("sku")
    if new_sku and new_sku.lower() != product.sku.lower():
        if Product.all_objects.filter(sku__iexact=new_sku).exclude(pk=product.pk).exists():
            raise ConflictError(
                message="A product with this SKU already exists.",
                code="duplicate_sku",
                details={"sku": new_sku},
            )

    for field, value in data.items():
        setattr(product, field, value)
    product.full_clean(exclude=["uid", "created_at", "updated_at"])
    product.save()
    if product.weight_options_enabled and weight_options is not None:
        sync_weight_options(product, weight_options)
    logger.info("Product updated id=%s fields=%s", product.id, sorted(data))
    return product


@transaction.atomic
def delete_product(product: Product) -> None:
    """Soft-delete a product.

    Products are never hard deleted because historical order items reference
    them; the soft delete hides them from the storefront while keeping order
    history intact.
    """
    product.delete()
    logger.info("Product soft-deleted id=%s sku=%s", product.id, product.sku)


@transaction.atomic
def set_product_status(product: Product, status: str) -> Product:
    valid = {choice for choice, _ in Product.Status.choices}
    if status not in valid:
        raise BusinessRuleError(
            message=f"Invalid product status '{status}'.",
            code="invalid_status",
            details={"allowed": sorted(valid)},
        )
    product.status = status
    product.save(update_fields=["status", "updated_at"])
    return product


def get_product_or_404(identifier) -> Product:
    from apps.catalog.selectors import get_product

    product = get_product(identifier)
    if product is None:
        raise ResourceNotFoundError(
            message=f"Product '{identifier}' was not found.", code="product_not_found"
        )
    return product


def get_variant_or_404(product: Product, variant_id) -> "ProductVariant":
    """Resolve a quantity option, ensuring it belongs to ``product``."""
    from apps.catalog.models import ProductVariant

    variant = ProductVariant.objects.filter(product=product, pk=variant_id).first()
    if variant is None:
        raise ResourceNotFoundError(
            message="That quantity option was not found for this product.",
            code="variant_not_found",
            details={"product_id": product.id, "variant_id": variant_id},
        )
    return variant


# ---------------------------------------------------------------------------
# Product images
# ---------------------------------------------------------------------------
@transaction.atomic
def add_product_image(product: Product, *, image, alt_text="", display_order=None,
                      is_primary=False) -> ProductImage:
    if is_primary:
        product.images.filter(is_primary=True).update(is_primary=False)
    if display_order is None:
        last = product.images.order_by("-display_order").first()
        display_order = (last.display_order + 1) if last else 0

    gallery_image = ProductImage.objects.create(
        product=product,
        image=image,
        alt_text=alt_text or "",
        display_order=display_order,
        is_primary=is_primary,
    )
    logger.info("Product image added product=%s image=%s", product.id, gallery_image.id)
    return gallery_image


@transaction.atomic
def update_product_image(gallery_image: ProductImage, **data) -> ProductImage:
    if data.get("is_primary"):
        gallery_image.product.images.exclude(pk=gallery_image.pk).update(is_primary=False)
    for field, value in data.items():
        setattr(gallery_image, field, value)
    gallery_image.save()
    return gallery_image


@transaction.atomic
def delete_product_image(gallery_image: ProductImage) -> None:
    gallery_image.delete()
