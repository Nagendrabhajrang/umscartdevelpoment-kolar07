import { useEffect, useState } from "react";
import { Star } from "lucide-react";
import Badge from "../common/Badge";
import Button from "../common/Button";
import { catalogService } from "../../services/catalogService";
import { useNotification } from "../../context/NotificationContext";
import { formatMoney, titleCase } from "../../utils/format";

/**
 * Read-only product view, opened from the eye button on a product row.
 *
 * Shows the product's key facts and — underneath — every quantity option
 * (500 g / 1 kg / 500 ml …) with its old price, selling price and stock.
 * Featured toggling lives here too (the old eye button did it silently).
 */
export default function ProductViewModal({ product, onToggleFeatured, toggling = false }) {
  const { notify } = useNotification();
  const [variants, setVariants] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    catalogService
      .getVariants(product.id)
      .then((page) => {
        if (!cancelled) setVariants(page.results ?? []);
      })
      .catch((e) => {
        if (!cancelled) notify.error(e.message || "Could not load quantity options.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [product.id, notify]);

  const image = product.image_url;

  return (
    <div className="space-y-4">
      {/* Product summary */}
      <div className="flex gap-4 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
        {image ? (
          <img
            src={image}
            alt={product.name}
            className="h-24 w-24 shrink-0 rounded-lg border border-slate-200 bg-white object-cover"
          />
        ) : (
          <div className="grid h-24 w-24 shrink-0 place-items-center rounded-lg border border-slate-200 bg-white text-xs font-bold text-slate-400">
            No image
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone={product.status === "active" ? "green" : "slate"}>
              {titleCase(product.status || "")}
            </Badge>
            {product.is_featured && <Badge tone="violet">Featured</Badge>}
          </div>
          <h3 className="mt-1 truncate text-base font-extrabold text-slate-900">
            {product.name}
          </h3>
          <p className="text-xs text-slate-500">
            {product.sku} · {product.category_name || "Uncategorised"}
            {product.brand ? ` · ${product.brand}` : ""}
          </p>
          <div className="mt-1.5 flex items-end gap-2">
            <span className="text-lg font-extrabold text-slate-900">
              {formatMoney(product.selling_price)}
            </span>
            {Number(product.mrp) > Number(product.selling_price) && (
              <span className="pb-0.5 text-xs text-slate-400 line-through">
                {formatMoney(product.mrp)}
              </span>
            )}
            {Number(product.discount_percent) > 0 && (
              <span className="pb-0.5 text-xs font-bold text-brand-700">
                {Math.round(Number(product.discount_percent))}% off
              </span>
            )}
          </div>
          <Button
            size="sm"
            variant={product.is_featured ? "secondary" : "outline"}
            loading={toggling}
            onClick={onToggleFeatured}
            leftIcon={<Star className={`h-3.5 w-3.5 ${product.is_featured ? "fill-amber-400 text-amber-500" : ""}`} />}
            className="mt-2"
          >
            {product.is_featured ? "Remove from featured" : "Mark as featured"}
          </Button>
        </div>
      </div>

      {/* All quantity options, listed under the product */}
      <div>
        <h3 className="mb-1.5 text-[11px] font-bold uppercase tracking-wide text-slate-500">
          Quantity options ({loading ? "…" : variants.length})
        </h3>
        {loading ? (
          <p className="text-sm text-slate-400">Loading…</p>
        ) : variants.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-sm text-slate-500">
            This product has no quantity options yet — it sells at its single
            price. Use the <strong>+</strong> button on the product row to add
            options like 500 g or 1 L.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-left text-[11px] font-bold uppercase tracking-wide text-slate-500">
                  <th className="px-3 py-2">Quantity</th>
                  <th className="px-3 py-2 text-right">Old price</th>
                  <th className="px-3 py-2 text-right">Selling price</th>
                  <th className="px-3 py-2 text-right">Stock</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {variants.map((v) => (
                  <tr key={v.id} className="bg-white">
                    <td className="px-3 py-2 font-bold text-slate-900">{v.label}</td>
                    <td className="px-3 py-2 text-right text-slate-400 line-through">
                      {formatMoney(v.mrp)}
                    </td>
                    <td className="px-3 py-2 text-right font-semibold text-slate-900">
                      {formatMoney(v.selling_price)}
                    </td>
                    <td
                      className={`px-3 py-2 text-right font-semibold ${
                        v.stock > 0 ? "text-slate-700" : "text-rose-600"
                      }`}
                    >
                      {v.stock > 0 ? v.stock : "Out of stock"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!loading && variants.length > 0 && (
          <p className="mt-1.5 text-[11px] text-slate-500">
            Customers pick one of these on the product page and pay its price.
            Edit them with the <strong>+</strong> button on the product row.
          </p>
        )}
      </div>
    </div>
  );
}
