import { useEffect, useState } from "react";
import { catalogService } from "../../services/catalogService";
import {
  makeWeightRows,
  withProductWeightDefaults,
  WEIGHT_BASE_LABEL,
} from "../../utils/weightOptions";

const inputClass =
  "h-9 w-full rounded-lg border border-slate-300 bg-white px-2 text-xs text-slate-900 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100 disabled:bg-slate-50 disabled:text-slate-400";

/**
 * Preset-weight editor embedded in both Add Product and Edit Product.
 * Rows are controlled by ProductForm so they can be saved in the same
 * product request. Existing standard options are loaded but never deleted.
 */
export default function WeightPresetEditor({
  product, rows, onChange, error, baseMrp = "", baseSellingPrice = "",
}) {
  const [loading, setLoading] = useState(Boolean(product?.id));
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let cancelled = false;
    if (!product?.id) {
      onChange(makeWeightRows());
      setLoading(false);
      return undefined;
    }

    setLoading(true);
    setLoadError("");
    catalogService
      .getVariants(product.id)
      .then((page) => {
        if (!cancelled) onChange(makeWeightRows(page.results || []));
      })
      .catch(() => {
        if (cancelled) return;
        setLoadError("Could not load existing options; you can still enter new weights.");
        onChange(makeWeightRows());
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [product?.id, onChange]);

  useEffect(() => {
    if (!rows) return;
    const next = withProductWeightDefaults(rows, {
      mrp: baseMrp,
      selling_price: baseSellingPrice,
    }, { overwrite: true });
    if (next !== rows) onChange(next);
  }, [rows, baseMrp, baseSellingPrice, onChange]);

  const currentRows = rows || makeWeightRows([], {
    mrp: baseMrp,
    selling_price: baseSellingPrice,
  });

  const updateRow = (index, field, value) => {
    onChange(currentRows.map((row, rowIndex) =>
      rowIndex === index ? { ...row, [field]: value } : row,
    ));
  };

  return (
    <section className="rounded-xl border border-brand-200 bg-brand-50/40 p-3.5" aria-label="Preset weight options">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-slate-900">Preset weight options</h3>
          <p className="mt-1 text-xs leading-relaxed text-slate-600">
            Tick the weights customers should see. MRP and selling prices are calculated automatically from the product’s per-kg prices above—no manual price entry is needed.
            Stock is taken automatically from the product’s available stock.
          </p>
        </div>
        <span className="rounded-full bg-white px-2.5 py-1 text-[11px] font-bold text-brand-700 ring-1 ring-brand-200">
          g / kg
        </span>
      </div>

      {(error || loadError) && (
        <p role="alert" className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700">
          {error || loadError}
        </p>
      )}

      {loading ? (
        <p className="mt-3 text-xs text-slate-500">Loading existing quantity options…</p>
      ) : (
        <div className="mt-3 max-h-80 overflow-auto rounded-lg border border-slate-200 bg-white">
          <div className="min-w-[480px]">
            <div className="grid grid-cols-[28px_76px_1fr_1fr] gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-slate-500">
              <span>Show</span><span>Weight</span><span>MRP ₹</span><span>Selling ₹</span>
            </div>
            {currentRows.map((row, index) => (
              <div
                key={row.label}
                className="grid grid-cols-[28px_76px_1fr_1fr] items-center gap-2 border-b border-slate-100 px-3 py-2 last:border-b-0"
              >
                <input
                  type="checkbox"
                  checked={row.enabled}
                  onChange={(event) => updateRow(index, "enabled", event.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                  aria-label={`Offer ${row.label}`}
                  title={`Offer ${row.label}`}
                />
                <span className="text-xs font-bold text-slate-800">
                  {row.label}
                  {row.label === WEIGHT_BASE_LABEL ? <span className="ml-1 text-[9px] font-medium text-brand-600">base</span> : null}
                </span>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={row.mrp}
                  disabled={!row.enabled}
                  readOnly
                  aria-readonly="true"
                  className={`${inputClass} bg-slate-50`}
                  placeholder="0.00"
                  aria-label={`${row.label} MRP`}
                />
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={row.selling_price}
                  disabled={!row.enabled}
                  readOnly
                  aria-readonly="true"
                  className={`${inputClass} bg-slate-50`}
                  placeholder="0.00"
                  aria-label={`${row.label} selling price`}
                />
              </div>
            ))}
          </div>
        </div>
      )}
      <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
        Prices update automatically whenever the product’s main MRP or selling price changes. Available presets are 50 g, 100 g, 250 g, 500 g, 750 g, 1 kg, 2 kg, 3 kg, 25 kg, 30 kg, 40 kg and 50 kg. Existing standard quantity options stay unchanged and separate, even when their labels match a preset.
      </p>
    </section>
  );
}
