/* Preset weights for the loose-product checkbox in Add/Edit Product.
 * Keep this list in sync with backend/apps/catalog/weight_options.py. */
export const WEIGHT_PRESETS = [
  { label: "50 g", grams: 50 },
  { label: "100 g", grams: 100 },
  { label: "250 g", grams: 250 },
  { label: "500 g", grams: 500 },
  { label: "750 g", grams: 750 },
  { label: "1 kg", grams: 1000 },
  { label: "2 kg", grams: 2000 },
  { label: "3 kg", grams: 3000 },
  { label: "25 kg", grams: 25000 },
  { label: "30 kg", grams: 30000 },
  { label: "40 kg", grams: 40000 },
  { label: "50 kg", grams: 50000 },
];

export const WEIGHT_BASE_LABEL = "1 kg";
export const WEIGHT_PRICE_FIELDS = ["mrp", "selling_price"];

/** Build editor rows from existing preset weights without touching old options. */
export function makeWeightRows(existing = [], basePrices = {}) {
  // A standard quantity option and a preset weight can legitimately have the
  // same label. Only weight rows belong to this editor; standard rows remain
  // available in the original Quantity options manager.
  const byLabel = new Map(
    existing
      .filter((variant) => variant.option_type === "weight")
      .map((variant) => [String(variant.label || "").trim().toLowerCase(), variant]),
  );
  const rows = WEIGHT_PRESETS.map((preset) => {
    const current = byLabel.get(preset.label.toLowerCase());
    return {
      label: preset.label,
      enabled: Boolean(current),
      mrp: current ? String(current.mrp) : "",
      selling_price: current ? String(current.selling_price) : "",
      stock: current ? String(current.stock) : "0",
    };
  });
  return withProductWeightDefaults(rows, basePrices, { overwrite: true });
}

/**
 * Calculate a pack price from the 1 kg price, rounded to the nearest paise.
 * For example, a 1 kg selling price of 100 gives 500 g = 50.00.
 */
export function calculateWeightPrice(basePrice, grams) {
  if (basePrice === "" || basePrice === null || basePrice === undefined) return "";
  const base = Number(basePrice);
  const weight = Number(grams);
  if (!Number.isFinite(base) || base < 0 || !Number.isFinite(weight) || weight <= 0) {
    return "";
  }
  const calculated = Math.round((base * weight * 100) / 1000) / 100;
  return calculated.toFixed(2);
}

function isBlankPrice(value) {
  return value === "" || value === null || value === undefined;
}

function isValidProductPrice(value) {
  if (isBlankPrice(value)) return false;
  const number = Number(value);
  return Number.isFinite(number) && number >= 0;
}

/**
 * Use the product's main per-kg prices as defaults for preset rows.
 *
 * By default this only fills blank prices, so existing/manual overrides win.
 * When the product kg price changes, `overwrite` recalculates every preset so
 * the editor does not keep showing prices from the earlier kg price.
 */
export function withProductWeightDefaults(rows, basePrices = {}, { overwrite = false } = {}) {
  if (!Array.isArray(rows)) return rows;
  const next = rows.map((row) => ({ ...row }));
  const baseRow = next.find((row) => row.label === WEIGHT_BASE_LABEL);
  const baseValues = {
    mrp: baseRow?.mrp,
    selling_price: baseRow?.selling_price,
  };
  let changed = false;

  for (const field of WEIGHT_PRICE_FIELDS) {
    if (!isValidProductPrice(basePrices[field])) continue;
    if (overwrite || !baseRow || isBlankPrice(baseValues[field])) {
      const calculatedBase = calculateWeightPrice(basePrices[field], 1000);
      if (calculatedBase === "") continue;
      baseValues[field] = calculatedBase;
      if (baseRow && baseRow[field] !== calculatedBase) {
        baseRow[field] = calculatedBase;
        changed = true;
      }
    }
  }

  for (const row of next) {
    if (row.label === WEIGHT_BASE_LABEL) continue;
    const preset = WEIGHT_PRESETS.find((item) => item.label === row.label);
    const grams = Number(row.grams ?? preset?.grams);
    if (!Number.isFinite(grams) || grams <= 0) continue;
    for (const field of WEIGHT_PRICE_FIELDS) {
      if (overwrite && !isValidProductPrice(basePrices[field])) continue;
      if (!overwrite && !isBlankPrice(row[field])) continue;
      const calculated = calculateWeightPrice(baseValues[field], grams);
      if (calculated === "") continue;
      if (row[field] !== calculated) {
        row[field] = calculated;
        changed = true;
      }
    }
  }
  return changed ? next : rows;
}

/**
 * Recalculate enabled preset rows from the 1 kg row.
 *
 * Existing standard/quantity options are separate rows and are never changed
 * here. `fields` lets a base MRP edit recalculate only MRPs, and a base selling-price
 * edit recalculate only selling prices. `onlyLabel` is used when a row is first
 * enabled so unrelated manual overrides are not overwritten.
 */
export function calculateWeightRows(rows, { onlyLabel = null, fields = WEIGHT_PRICE_FIELDS } = {}) {
  if (!Array.isArray(rows)) return rows;
  const baseRow = rows.find((row) => row.label === WEIGHT_BASE_LABEL);
  if (!baseRow?.enabled) return rows;

  return rows.map((row) => {
    if (
      row.label === WEIGHT_BASE_LABEL
      || !row.enabled
      || (onlyLabel && row.label !== onlyLabel)
    ) {
      return row;
    }
    const preset = WEIGHT_PRESETS.find((item) => item.label === row.label);
    const grams = Number(row.grams ?? preset?.grams);
    const next = { ...row };
    for (const field of fields) {
      if (!WEIGHT_PRICE_FIELDS.includes(field)) continue;
      const calculated = calculateWeightPrice(baseRow[field], grams);
      if (calculated !== "") next[field] = calculated;
    }
    return next;
  });
}

export function weightOptionsPayload(rows, { stock = null } = {}) {
  return (rows || [])
    .filter((row) => row.enabled)
    .map((row) => {
      const resolvedStock = stock === null || stock === undefined
        ? (isBlankPrice(row.stock) ? 0 : Number(row.stock))
        : Number(stock);
      return {
        label: row.label,
        mrp: Number(row.mrp).toFixed(2),
        selling_price: Number(row.selling_price).toFixed(2),
        stock: Number.isFinite(resolvedStock) && resolvedStock >= 0
          ? Math.trunc(resolvedStock)
          : 0,
      };
    });
}
