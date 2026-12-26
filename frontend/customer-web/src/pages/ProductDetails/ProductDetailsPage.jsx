import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useFetch } from "../../hooks";
import { catalogService } from "../../services/catalogService";
import { useCart } from "../../context/CartContext";
import ProductCarousel from "../../components/product/ProductCarousel";
import QuantityStepper from "../../components/common/QuantityStepper";
import Button from "../../components/common/Button";
import Badge from "../../components/common/Badge";
import Skeleton from "../../components/common/Skeleton";
import ErrorState from "../../components/common/ErrorState";
import HorizontalScrollRail from "../../components/common/HorizontalScrollRail";
import { formatMoney } from "../../utils/format";
import "./ProductDetailsPage.css";

/** Single product: gallery-ish image, price block, quantity, add to cart. */
export default function ProductDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { add, quantityFor, busyProduct } = useCart();
  const [qty, setQty] = useState(1);
  /* Which quantity option (500 g / 1 kg …) is picked. Reset when navigating
   * to another product so the old size never carries over. */
  const [selectedVariantId, setSelectedVariantId] = useState(null);

  const { data: product, loading, error, reload } = useFetch(() => catalogService.getProduct(id), [id]);
  const related = useFetch(() => catalogService.getRelated(id), [id]);

  useEffect(() => {
    setSelectedVariantId(null);
    setQty(1);
  }, [id]);

  if (loading) {
    return (
      <div className="container-page py-6">
        <div className="grid gap-6 lg:grid-cols-2">
          <Skeleton className="aspect-square w-full rounded-2xl" />
          <div className="space-y-3">
            <Skeleton className="h-7 w-3/4" />
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-10 w-1/2" />
            <Skeleton className="h-24 w-full rounded-xl" />
          </div>
        </div>
      </div>
    );
  }

  if (error || !product) {
    return (
      <div className="container-page py-10">
        <ErrorState error={error} onRetry={reload} title="That product could not be loaded" />
      </div>
    );
  }

  /* Quantity options: pick the first one by default; every price, stock line
   * and the add-to-cart call follow the selection. */
  const allVariants = Array.isArray(product.variants) ? product.variants : [];
  // Weight mode is preset-only for customers. Standard quantity rows remain
  // in the admin and are shown only while the product checkbox is off.
  const variants = allVariants.filter((variant) =>
    product.weight_options_enabled
      ? variant.option_type === "weight"
      : variant.option_type !== "weight",
  );
  const defaultVariant = product.weight_options_enabled
    ? variants.find((variant) => variant.option_type === "weight") || variants[0] || null
    : variants[0] || null;
  const selectedVariant =
    (selectedVariantId != null &&
      variants.find((v) => String(v.id) === String(selectedVariantId))) ||
    defaultVariant;

  const price = selectedVariant
    ? Number(selectedVariant.selling_price)
    : Number(product.selling_price);
  const mrp = selectedVariant ? Number(selectedVariant.mrp) : Number(product.mrp);
  const availableQty = selectedVariant
    ? Number(selectedVariant.stock)
    : Number(product.available_quantity ?? 0);
  const weightOptionsMissing = Boolean(product.weight_options_enabled && variants.length === 0);
  const outOfStock = weightOptionsMissing || (selectedVariant
    ? availableQty <= 0
    : product.in_stock === false);

  const inCart = quantityFor(product.id, selectedVariant ? selectedVariant.id : null);
  const busy = busyProduct === product.id;
  const image = product.primary_image || product.image_url;
  const discount = mrp > price ? Math.round(((mrp - price) / mrp) * 100) : 0;

  return (
    <div className="container-page py-5 usm-page usm-product-detail">
      <nav className="mb-4 flex flex-wrap items-center gap-1.5 text-xs text-slate-500" aria-label="Breadcrumb">
        <Link to="/" className="hover:text-brand-700">Home</Link>
        <span aria-hidden="true">/</span>
        <Link to="/products" className="hover:text-brand-700">Products</Link>
        {product.category_name ? (
          <>
            <span aria-hidden="true">/</span>
            <Link to={`/products?category=${product.category}`} className="hover:text-brand-700">
              {product.category_name}
            </Link>
          </>
        ) : null}
      </nav>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Image */}
        <div className="usm-product-detail__image relative overflow-hidden rounded-2xl border border-slate-200 bg-white p-4">
          {image ? (
            <img src={image} alt={product.name} className="mx-auto aspect-square w-full max-w-md object-contain" />
          ) : (
            <div className="grid aspect-square place-items-center text-slate-300">
              <svg viewBox="0 0 24 24" className="h-16 w-16" fill="none" stroke="currentColor" strokeWidth="1.5">
                <rect x="3" y="3" width="18" height="18" rx="2" />
                <path d="m21 15-5-5L5 21" />
              </svg>
            </div>
          )}
          {discount > 0 ? (
            <span className="absolute left-4 top-4 rounded-lg bg-brand-600 px-2 py-1 text-xs font-bold text-white">
              {discount}% OFF
            </span>
          ) : null}

          {/* Preset packs use selectable cards so customers can compare the
              calculated price and availability before adding to cart. */}
          {product.weight_options_enabled && variants.length > 0 ? (
            <div className="usm-weight-selector">
              <div className="usm-weight-selector__header">
                <div>
                  <span className="usm-weight-selector__eyebrow">Pack size</span>
                  <h2>Select weight</h2>
                </div>
                <span className="usm-weight-selector__badge">Auto prices</span>
              </div>
              <p className="usm-weight-selector__intro">
                Choose a pack. Its price and availability update automatically.
              </p>
              <HorizontalScrollRail
                className="usm-weight-selector__carousel"
                trackClassName="usm-weight-selector__grid"
                label="weight options"
              >
                {variants.map((variant) => {
                  const active = Boolean(
                    selectedVariant && String(variant.id) === String(selectedVariant.id),
                  );
                  const disabled = Number(variant.stock) <= 0;
                  const variantMrp = Number(variant.mrp);
                  const variantPrice = Number(variant.selling_price);
                  return (
                    <button
                      key={variant.id}
                      type="button"
                      onClick={() => {
                        setSelectedVariantId(variant.id);
                        setQty(1);
                      }}
                      disabled={disabled}
                      aria-pressed={active}
                      title={disabled ? `${variant.label} — out of stock` : `Buy ${variant.label}`}
                      className={`usm-weight-option${active ? " is-selected" : ""}${disabled ? " is-disabled" : ""}`}
                    >
                      <span className="usm-weight-option__top">
                        <span className="usm-weight-option__label">{variant.label}</span>
                        <span className="usm-weight-option__check" aria-hidden="true">
                          {active ? "✓" : ""}
                        </span>
                      </span>
                      <span className="usm-weight-option__price">
                        {formatMoney(variant.selling_price)}
                      </span>
                      <span className="usm-weight-option__details">
                        {variantMrp > variantPrice ? (
                          <span className="usm-weight-option__mrp">
                            {formatMoney(variant.mrp)}
                          </span>
                        ) : null}
                        <span className={`usm-weight-option__status${disabled ? " is-out" : ""}`}>
                          {disabled ? "Out of stock" : "In stock"}
                        </span>
                      </span>
                    </button>
                  );
                })}
              </HorizontalScrollRail>
              <p className="usm-weight-selector__note">
                Prices are calculated from the product’s per-kg MRP and selling price.
              </p>
            </div>
          ) : null}
          {!product.weight_options_enabled && variants.length > 0 ? (
            <div
              className="mt-4 flex flex-wrap items-center justify-center gap-2"
              role="group"
              aria-label="Select quantity"
            >
              <span className="w-full text-center text-[11px] font-bold uppercase tracking-wide text-slate-400">
                Select quantity
              </span>
              {variants.map((v) => {
                const active =
                  selectedVariant && String(v.id) === String(selectedVariant.id);
                const disabled = Number(v.stock) <= 0;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => {
                      setSelectedVariantId(v.id);
                      setQty(1);
                    }}
                    disabled={disabled}
                    aria-pressed={active}
                    title={disabled ? `${v.label} — out of stock` : `Buy ${v.label}`}
                    className={`flex min-w-[5.5rem] flex-col items-center rounded-xl border px-3 py-1.5 transition ${
                      active
                        ? "border-brand-600 bg-brand-50 ring-2 ring-brand-500"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    } ${disabled ? "cursor-not-allowed opacity-50" : ""}`}
                  >
                    <span className="text-sm font-bold text-slate-900">{v.label}</span>
                    <span className="text-xs font-semibold text-slate-600">
                      {formatMoney(v.selling_price)}
                    </span>
                    {disabled ? (
                      <span className="text-[10px] font-bold uppercase text-rose-500">
                        Out of stock
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          ) : null}
          {weightOptionsMissing ? (
            <p className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-center text-xs font-semibold text-amber-800">
              Weight options have not been configured for this product yet.
            </p>
          ) : null}
        </div>

        {/* Buy box */}
        <div className="usm-product-detail__buy">
          <div className="flex flex-wrap items-center gap-1.5">
            {product.brand ? <Badge tone="info">{product.brand}</Badge> : null}
            {product.is_vegetarian ? <Badge tone="success">Veg</Badge> : null}
            {product.category_name ? <Badge>{product.category_name}</Badge> : null}
            {outOfStock ? <Badge tone="danger">Out of stock</Badge> : null}
          </div>

          <h1 className="mt-2.5 text-2xl font-extrabold leading-tight tracking-tight text-slate-900">
            {product.name}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {selectedVariant ? selectedVariant.label : product.unit_label}
          </p>

          {/* Price of the selected option (or the product's own price when it
              has no options). */}
          <div className="mt-4 flex items-end gap-2.5">
            <span className="text-3xl font-extrabold text-slate-900">{formatMoney(price)}</span>
            {mrp > price ? (
              <>
                <span className="pb-1 text-sm text-slate-400 line-through">{formatMoney(mrp)}</span>
                <span className="pb-1 text-sm font-bold text-brand-700">
                  Save {formatMoney(mrp - price)}
                </span>
              </>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-500">Inclusive of all taxes</p>

          {!outOfStock ? (
            <p className="mt-2 text-xs font-semibold text-slate-600">
              {availableQty > 10 ? "In stock" : `Only ${availableQty} left`}
            </p>
          ) : null}

          {/* Quantity + add */}
          <div className="mt-5 flex flex-wrap items-center gap-2.5">
            <QuantityStepper
              value={qty}
              onChange={(v) => setQty(Math.max(1, v))}
              max={Math.min(99, availableQty || 99)}
              disabled={outOfStock}
            />
            <Button
              size="lg"
              onClick={() => add(product.id, qty, selectedVariant ? selectedVariant.id : null)}
              loading={busy}
              disabled={outOfStock}
              className="flex-1 sm:flex-none"
            >
              {outOfStock ? "Out of stock" : inCart > 0 ? `Add ${qty} more (${inCart} in cart)` : "Add to cart"}
            </Button>
            <Button size="lg" variant="secondary" as={Link} to="/cart">
              Go to cart
            </Button>
          </div>

          {inCart > 0 ? (
            <button
              type="button"
              onClick={() => navigate("/cart")}
              className="mt-3 text-sm font-semibold text-brand-700 hover:underline"
            >
              Go to cart ({inCart}) →
            </button>
          ) : null}

          {product.description ? (
            <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-4">
              <h2 className="text-sm font-bold text-slate-900">About this product</h2>
              <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{product.description}</p>
            </div>
          ) : null}

          <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 rounded-2xl border border-slate-200 bg-white p-4 text-sm">
            {[
              ["SKU", product.sku],
              ["Unit", selectedVariant ? selectedVariant.label : product.unit_label],
              ["Category", product.category_name || product.parent_category],
              ["Brand", product.brand],
            ]
              .filter(([, v]) => v)
              .map(([k, v]) => (
                <div key={k}>
                  <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">{k}</dt>
                  <dd className="text-sm text-slate-700">{v}</dd>
                </div>
              ))}
          </dl>
        </div>
      </div>

      <ProductCarousel
        title="Often bought with this"
        products={related.data?.results ?? related.data ?? []}
      />
    </div>
  );
}
