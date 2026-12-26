import { useEffect, useState } from "react";
import { catalogService } from "../../services/catalogService";
import {
  makeWeightRows,
  withProductWeightDefaults,
  WEIGHT_BASE_LABEL,
} from "../../utils/weightOptions";
import "./WeightPresetEditor.css";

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
    <section className="weight-preset-editor" aria-label="Preset weight options">
      <div className="weight-preset-editor__header">
        <div className="weight-preset-editor__heading">
          <span className="weight-preset-editor__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M6 8h12l2 12H4L6 8Z" />
              <path d="M9 8a3 3 0 0 1 6 0" />
            </svg>
          </span>
          <div className="weight-preset-editor__copy">
            <div className="weight-preset-editor__title-row">
              <h3>Preset weight options</h3>
              <span className="weight-preset-editor__auto-badge">Auto calculated</span>
            </div>
            <p>
              Tick the weights customers should see. MRP and selling prices are calculated from the product’s per-kg prices above.
            </p>
          </div>
        </div>
        <span className="weight-preset-editor__unit">g / kg</span>
      </div>

      {(error || loadError) && (
        <p role="alert" className="weight-preset-editor__error">
          {error || loadError}
        </p>
      )}

      {loading ? (
        <div className="weight-preset-editor__loading">
          <span className="weight-preset-editor__spinner" aria-hidden="true" />
          <span>Loading existing quantity options…</span>
        </div>
      ) : (
        <div className="weight-preset-editor__table-wrap" aria-label="Available preset weights">
          <div className="weight-preset-editor__table">
            <div className="weight-preset-editor__table-header">
              <span>Show</span>
              <span>Weight</span>
              <span>MRP ₹</span>
              <span>Selling ₹</span>
            </div>
            {currentRows.map((row, index) => (
              <div
                key={row.label}
                className={`weight-preset-editor__row${row.enabled ? " is-selected" : ""}`}
              >
                <span className="weight-preset-editor__checkbox-wrap">
                  <input
                    type="checkbox"
                    checked={row.enabled}
                    onChange={(event) => updateRow(index, "enabled", event.target.checked)}
                    className="weight-preset-editor__checkbox"
                    aria-label={`Offer ${row.label}`}
                    title={`Offer ${row.label}`}
                  />
                </span>
                <span className="weight-preset-editor__weight">
                  {row.label}
                  {row.label === WEIGHT_BASE_LABEL ? <span className="weight-preset-editor__base">base</span> : null}
                </span>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={row.mrp}
                  disabled={!row.enabled}
                  readOnly
                  aria-readonly="true"
                  className="weight-preset-editor__price-input weight-preset-editor__price-input--mrp"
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
                  className="weight-preset-editor__price-input weight-preset-editor__price-input--selling"
                  placeholder="0.00"
                  aria-label={`${row.label} selling price`}
                />
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="weight-preset-editor__footer">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 11v5M12 8h.01" />
        </svg>
        <p>
          Prices update when the main product prices change. Stock is inherited from the product’s available stock.
          Existing standard quantity options stay unchanged.
        </p>
      </div>
    </section>
  );
}
