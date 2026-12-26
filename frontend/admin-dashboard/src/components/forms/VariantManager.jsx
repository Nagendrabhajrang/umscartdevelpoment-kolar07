import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Trash2, X } from "lucide-react";
import Input from "../common/Input";
import Select from "../common/Select";
import Button from "../common/Button";
import { catalogService } from "../../services/catalogService";
import { useNotification } from "../../context/NotificationContext";
import { formatMoney } from "../../utils/format";

const EMPTY_FORM = { label: "", unit: "", mrp: "", selling_price: "", stock: "" };

/* Units the shopper picks from; the saved label is "<value> <unit>"
 * (e.g. "500 g", "1 L"). Empty unit = the typed text is used as-is. */
const UNITS = [
  { value: "", label: "— custom text —" },
  { value: "g", label: "g (grams)" },
  { value: "kg", label: "kg (kilograms)" },
  { value: "ml", label: "ml (millilitres)" },
  { value: "L", label: "L (litres)" },
  { value: "piece", label: "piece" },
  { value: "pack", label: "pack" },
  { value: "dozen", label: "dozen" },
  { value: "bunch", label: "bunch" },
];

/** Split a saved label ("500 g") back into value + unit for editing. */
function parseLabel(label) {
  const text = (label || "").trim();
  const parts = text.split(/\s+/);
  if (parts.length >= 2) {
    const last = parts[parts.length - 1].toLowerCase();
    const match = UNITS.find((u) => u.value && u.value.toLowerCase() === last);
    if (match) return { value: parts.slice(0, -1).join(" "), unit: match.value };
  }
  return { value: text, unit: "" };
}

/**
 * Quantity options for one product ("1 kg", "500 g", "1 L" …).
 *
 * Opened from the "+" button on a product row. Each option carries its own
 * old price (MRP), selling price and stock; customers pick one on the product
 * page and pay that option's price. Plain controlled inputs - the dialog is
 * small enough that the full react-hook-form + zod stack would be overkill.
 */
export default function VariantManager({ product, onDirty }) {
  const { notify } = useNotification();
  const [variants, setVariants] = useState([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(EMPTY_FORM);
  const [errors, setErrors] = useState({});
  const [editingId, setEditingId] = useState(null);
  const [saving, setSaving] = useState(false);
  const [pendingDeleteId, setPendingDeleteId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const page = await catalogService.getVariants(product.id);
      // This manager is for the original quantity options. Preset weights are
      // edited in the shared Add/Edit Product form, including same-label rows.
      setVariants((page.results || []).filter((variant) => variant.option_type !== "weight"));
    } catch (e) {
      notify.error(e.message || "Could not load quantity options.");
    } finally {
      setLoading(false);
    }
  }, [product.id, notify]);

  useEffect(() => {
    load();
  }, [load]);

  const resetForm = () => {
    setForm(EMPTY_FORM);
    setErrors({});
    setEditingId(null);
    setPendingDeleteId(null);
  };

  const setField = (key) => (e) => {
    setForm((f) => ({ ...f, [key]: e.target.value }));
    setErrors((err) => ({ ...err, [key]: undefined }));
  };

  const validate = () => {
    const next = {};
    const label = form.label.trim();
    const mrp = Number(form.mrp);
    const selling = Number(form.selling_price);
    const stock = Number(form.stock);

    if (!label) next.label = "Quantity is required, e.g. 500 or 1.";
    else if (`${label} ${form.unit}`.trim().length > 60) {
      next.label = "Keep the quantity under 60 characters.";
    }
    if (form.mrp === "" || Number.isNaN(mrp) || mrp < 0) {
      next.mrp = "Enter the old price (0 or more).";
    }
    if (form.selling_price === "" || Number.isNaN(selling) || selling < 0) {
      next.selling_price = "Enter the selling price (0 or more).";
    } else if (!Number.isNaN(mrp) && selling > mrp) {
      next.selling_price = "Selling price cannot be above the old price.";
    }
    if (form.stock === "" || Number.isNaN(stock) || stock < 0 || !Number.isInteger(stock)) {
      next.stock = "Enter stock as a whole number (0 or more).";
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!validate()) return;
    setSaving(true);
    try {
      const payload = {
        product: product.id,
        label: form.unit
          ? `${form.label.trim()} ${form.unit}`
          : form.label.trim(),
        mrp: Number(form.mrp).toFixed(2),
        selling_price: Number(form.selling_price).toFixed(2),
        stock: Number(form.stock),
      };
      if (editingId) {
        await catalogService.updateVariant(editingId, payload);
        notify.success(`Updated ${payload.label}`);
      } else {
        await catalogService.createVariant(payload);
        notify.success(`Added ${payload.label} to ${product.name}`);
      }
      resetForm();
      await load();
      onDirty?.();
    } catch (err) {
      notify.error(err.message || "Could not save this quantity option.");
    } finally {
      setSaving(false);
    }
  };

  const startEdit = (variant) => {
    setEditingId(variant.id);
    setPendingDeleteId(null);
    setErrors({});
    const parsed = parseLabel(variant.label);
    setForm({
      ...parsed,
      mrp: String(variant.mrp),
      selling_price: String(variant.selling_price),
      stock: String(variant.stock),
    });
  };

  const remove = async (variant) => {
    if (pendingDeleteId !== variant.id) {
      setPendingDeleteId(variant.id);
      return;
    }
    setSaving(true);
    try {
      await catalogService.deleteVariant(variant.id);
      notify.success(`Removed ${variant.label}`);
      if (editingId === variant.id) resetForm();
      else setPendingDeleteId(null);
      await load();
      onDirty?.();
    } catch (err) {
      notify.error(err.message || "Could not delete this option.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Existing options */}
      <div>
        <h3 className="mb-1.5 text-[11px] font-bold uppercase tracking-wide text-slate-500">
          Quantity options ({variants.length})
        </h3>
        {loading ? (
          <p className="text-sm text-slate-400">Loading…</p>
        ) : variants.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-sm text-slate-500">
            No quantity options yet. Add the first one below — customers will be
            able to pick it on the product page.
          </p>
        ) : (
          <ul className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200">
            {variants.map((v) => (
              <li
                key={v.id}
                className={`flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 ${
                  editingId === v.id ? "bg-brand-50" : "bg-white"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-bold text-slate-900">
                    {v.label}
                    {Number(v.mrp) > Number(v.selling_price) && (
                      <span className="ml-2 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700">
                        {Math.round(
                          ((Number(v.mrp) - Number(v.selling_price)) / Number(v.mrp)) * 100,
                        )}
                        % OFF
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-slate-500">
                    <span className="font-semibold text-slate-700">
                      {formatMoney(v.selling_price)}
                    </span>
                    {Number(v.mrp) > Number(v.selling_price) && (
                      <span className="ml-1 line-through">{formatMoney(v.mrp)}</span>
                    )}
                    <span className="mx-1.5">·</span>
                    <span className={v.stock > 0 ? "text-slate-600" : "font-semibold text-rose-600"}>
                      {v.stock > 0 ? `${v.stock} in stock` : "Out of stock"}
                    </span>
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => startEdit(v)}
                    title={`Edit ${v.label}`}
                    className="rounded p-1.5 text-slate-500 hover:bg-brand-50 hover:text-brand-700"
                  >
                    <Pencil className="h-4 w-4" aria-hidden="true" />
                    <span className="sr-only">Edit {v.label}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => remove(v)}
                    disabled={saving}
                    title={`Delete ${v.label}`}
                    className={`rounded p-1.5 ${
                      pendingDeleteId === v.id
                        ? "bg-rose-600 text-white hover:bg-rose-700"
                        : "text-slate-500 hover:bg-rose-50 hover:text-rose-700"
                    }`}
                  >
                    {pendingDeleteId === v.id ? (
                      <span className="px-0.5 text-[11px] font-bold">Confirm?</span>
                    ) : (
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    )}
                    <span className="sr-only">Delete {v.label}</span>
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {pendingDeleteId && (
          <p className="mt-1.5 text-xs font-semibold text-rose-600">
            Click Confirm again to delete this option. Items already in carts or
            past orders keep their saved prices.
          </p>
        )}
      </div>

      {/* Add / edit form */}
      <form onSubmit={submit} noValidate className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
        <div className="flex items-center justify-between">
          <h3 className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
            {editingId ? "Edit option" : "Add option"}
          </h3>
          {editingId && (
            <button
              type="button"
              onClick={resetForm}
              className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-slate-700"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Cancel edit
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Input
            label="Quantity value"
            required
            placeholder="e.g. 500, 1, 1/2"
            value={form.label}
            onChange={setField("label")}
            error={errors.label}
          />
          <Select
            label="Unit"
            required
            options={UNITS}
            value={form.unit}
            onChange={setField("unit")}
            aria-label="Unit"
          />
        </div>
        <p className="-mt-1 text-[11px] text-slate-500">
          Saved as{" "}
          <span className="font-semibold text-slate-700">
            {form.label.trim() && form.unit
              ? `${form.label.trim()} ${form.unit}`
              : form.label.trim() || "…"}
          </span>{" "}
          — choose g, kg, ml, L, piece, pack, dozen or bunch, or custom text.
        </p>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Input
            label="Old price (MRP)"
            required
            type="number"
            min="0"
            step="0.01"
            placeholder="e.g. 100"
            value={form.mrp}
            onChange={setField("mrp")}
            error={errors.mrp}
          />
          <Input
            label="Selling price"
            required
            type="number"
            min="0"
            step="0.01"
            placeholder="e.g. 90"
            value={form.selling_price}
            onChange={setField("selling_price")}
            error={errors.selling_price}
          />
          <Input
            label="Stock"
            required
            type="number"
            min="0"
            step="1"
            placeholder="e.g. 25"
            value={form.stock}
            onChange={setField("stock")}
            error={errors.stock}
          />
        </div>

        <div className="flex items-center gap-2">
          <Button type="submit" loading={saving} leftIcon={<Plus className="h-4 w-4" />}>
            {editingId ? "Save changes" : "Add option"}
          </Button>
          {editingId && (
            <Button type="button" variant="secondary" onClick={resetForm}>
              Cancel
            </Button>
          )}
        </div>
        <p className="text-[11px] leading-relaxed text-slate-500">
          The customer sees these options under the product image and pays the
          price of the one they pick. Each option keeps its own stock counter.
        </p>
      </form>
    </div>
  );
}
