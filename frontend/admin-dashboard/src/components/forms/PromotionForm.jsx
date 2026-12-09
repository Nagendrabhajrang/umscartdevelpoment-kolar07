import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Save } from "lucide-react";
import Input from "../common/Input";
import Select from "../common/Select";
import Textarea from "../common/Textarea";
import Button from "../common/Button";
import { promotionSchema, applyServerErrors } from "../../validations";
import { DISCOUNT_TYPES } from "../../utils/constants";
import { promotionService } from "../../services/promotionService";
import { useNotification } from "../../context/NotificationContext";
import { formatMoney, toDateInput } from "../../utils/format";

/** Promotion / coupon create-edit. Mirrors PromotionWriteRequest. */
export default function PromotionForm({
  promotion = null,
  categories = [],
  products = [],
  onSaved,
  onCancel,
}) {
  const { notify } = useNotification();
  const [saving, setSaving] = useState(false);
  const [productQuery, setProductQuery] = useState("");
  const isEdit = Boolean(promotion?.id);

  const initialProductIds = useMemo(
    () =>
      Array.isArray(promotion?.products)
        ? promotion.products.map((p) => Number(typeof p === "object" ? p.id : p)).filter(Boolean)
        : [],
    [promotion],
  );

  const {
    register,
    handleSubmit,
    setError,
    setValue,
    watch,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(promotionSchema),
    defaultValues: {
      name: promotion?.name || "",
      code: promotion?.code || "",
      description: promotion?.description || "",
      discount_type: promotion?.discount_type || "percentage",
      discount_value: promotion?.discount_value ?? "",
      max_discount_amount: promotion?.max_discount_amount ?? "",
      min_order_value: promotion?.min_order_value ?? "",
      min_item_quantity: promotion?.min_item_quantity || "",
      applies_to: promotion?.applies_to || "all",
      category: promotion?.category ? String(promotion.category) : "",
      products: initialProductIds,
      start_date: toDateInput(promotion?.start_date),
      end_date: toDateInput(promotion?.end_date),
      usage_limit_total: promotion?.usage_limit_total ?? "",
      usage_limit_per_customer: promotion?.usage_limit_per_customer ?? 1,
      first_order_only: promotion?.first_order_only || false,
      is_active: promotion?.is_active ?? true,
      is_visible: promotion?.is_visible ?? true,
      priority: promotion?.priority ?? 0,
    },
  });

  const discountType = watch("discount_type");
  const appliesTo = watch("applies_to");
  const selectedProducts = watch("products") || [];

  const filteredProducts = useMemo(() => {
    const q = productQuery.trim().toLowerCase();
    if (!q) return products;
    return products.filter(
      (p) =>
        (p.name || "").toLowerCase().includes(q) ||
        (p.sku || "").toLowerCase().includes(q),
    );
  }, [products, productQuery]);

  const toggleProduct = (productId) => {
    const next = selectedProducts.includes(productId)
      ? selectedProducts.filter((id) => id !== productId)
      : [...selectedProducts, productId];
    setValue("products", next, { shouldValidate: true });
  };

  const submit = async (values) => {
    setSaving(true);
    try {
      const payload = {
        name: values.name.trim(),
        code: values.code ? values.code.trim().toUpperCase() : null,
        description: values.description || "",
        discount_type: values.discount_type,
        discount_value:
          values.discount_type === "free_delivery"
            ? 0
            : Number(values.discount_value || 0),
        max_discount_amount:
          values.discount_type === "percentage" && values.max_discount_amount !== ""
            ? values.max_discount_amount
            : null,
        min_order_value: values.min_order_value === "" ? 0 : values.min_order_value,
        min_item_quantity:
          values.min_item_quantity === "" ? 0 : Number(values.min_item_quantity || 0),
        applies_to: values.applies_to || "all",
        category:
          values.applies_to === "category" && values.category
            ? Number(values.category)
            : null,
        products: values.applies_to === "products" ? values.products || [] : [],
        start_date: values.start_date || null,
        end_date: values.end_date || null,
        usage_limit_total:
          values.usage_limit_total === "" ? null : Number(values.usage_limit_total),
        usage_limit_per_customer:
          values.usage_limit_per_customer === ""
            ? 1
            : Number(values.usage_limit_per_customer),
        first_order_only: Boolean(values.first_order_only),
        is_active: Boolean(values.is_active),
        is_visible: Boolean(values.is_visible),
        priority: Number(values.priority || 0),
      };

      const saved = isEdit
        ? await promotionService.update(promotion.id, payload)
        : await promotionService.create(payload);
      notify.success(isEdit ? "Promotion updated" : "Promotion created");
      onSaved?.(saved);
    } catch (e) {
      applyServerErrors(e.details, setError);
      notify.error(e.message || "Could not save the promotion.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit(submit)} className="space-y-3" noValidate>
      <Input label="Promotion name" required {...register("name")} error={errors.name?.message} />
      <Input
        label="Coupon code"
        {...register("code")}
        error={errors.code?.message}
        hint="Leave blank for an automatic offer that needs no code"
        placeholder="e.g. SAVE50"
      />
      <Textarea label="Description" rows={2} {...register("description")} error={errors.description?.message} />

      <div className="grid gap-3 sm:grid-cols-3">
        <Select label="Discount type" options={DISCOUNT_TYPES} {...register("discount_type")} error={errors.discount_type?.message} />
        {discountType !== "free_delivery" ? (
          <Input
            label={discountType === "percentage" ? "Percent off (%)" : "Amount off (₹)"}
            required
            type="number"
            step="0.01"
            min="0"
            {...register("discount_value")}
            error={errors.discount_value?.message}
          />
        ) : (
          <div className="flex items-end pb-1">
            <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
              Waives the entire delivery charge when eligible.
            </p>
          </div>
        )}
        {discountType === "percentage" && (
          <Input
            label="Max discount (₹)"
            type="number"
            step="0.01"
            min="0"
            {...register("max_discount_amount")}
            error={errors.max_discount_amount?.message}
            hint="Optional cap for % offers"
          />
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Input label="Min order (₹)" type="number" step="0.01" min="0" {...register("min_order_value")} error={errors.min_order_value?.message} />
        <Input label="Min item qty" type="number" min="0" {...register("min_item_quantity")} error={errors.min_item_quantity?.message} />
        <Select
          label="Applies to"
          options={[
            { value: "all", label: "All products" },
            { value: "category", label: "A category" },
            { value: "products", label: "Specific products" },
          ]}
          {...register("applies_to")}
          error={errors.applies_to?.message}
        />
      </div>

      {appliesTo === "category" && (
        <Select
          label="Category"
          placeholder="Choose a category"
          options={categories.map((c) => ({ value: String(c.id), label: c.name }))}
          {...register("category")}
          error={errors.category?.message}
        />
      )}

      {appliesTo === "products" && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-700">
              Eligible products ({selectedProducts.length} selected)
            </span>
            <input
              type="search"
              value={productQuery}
              onChange={(e) => setProductQuery(e.target.value)}
              placeholder="Filter products…"
              className="h-7 w-44 rounded-lg border border-slate-300 px-2 text-xs focus:border-brand-500 focus:outline-none"
            />
          </div>
          <div className="max-h-40 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 bg-white">
            {filteredProducts.length === 0 ? (
              <p className="p-3 text-center text-xs text-slate-400">No matching products.</p>
            ) : (
              filteredProducts.map((p) => {
                const checked = selectedProducts.includes(p.id);
                return (
                  <label
                    key={p.id}
                    className="flex cursor-pointer items-center justify-between px-3 py-1.5 text-xs hover:bg-slate-50"
                  >
                    <span className="flex items-center gap-2 font-medium text-slate-800">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleProduct(p.id)}
                        className="h-3.5 w-3.5 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                      />
                      {p.name}
                    </span>
                    <span className="text-slate-500">{formatMoney(p.selling_price)}</span>
                  </label>
                );
              })
            )}
          </div>
          {errors.products?.message && (
            <p className="text-xs font-medium text-rose-600">{errors.products.message}</p>
          )}
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        <Input label="Starts" type="date" {...register("start_date")} error={errors.start_date?.message} />
        <Input label="Ends" type="date" {...register("end_date")} error={errors.end_date?.message} />
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Input label="Total uses" type="number" min="1" {...register("usage_limit_total")} error={errors.usage_limit_total?.message} hint="Blank = unlimited" />
        <Input label="Uses per customer" type="number" min="1" {...register("usage_limit_per_customer")} error={errors.usage_limit_per_customer?.message} />
        <Input label="Priority" type="number" min="0" {...register("priority")} error={errors.priority?.message} hint="Higher wins conflicts" />
      </div>

      <div className="flex flex-wrap gap-4">
        <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
          <input type="checkbox" {...register("is_active")} className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500" />
          Active
        </label>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
          <input type="checkbox" {...register("is_visible")} className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500" />
          Visible to customers
        </label>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
          <input type="checkbox" {...register("first_order_only")} className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500" />
          First order only
        </label>
      </div>

      <div className="sticky bottom-0 -mx-5 -mb-4 flex justify-end gap-2 border-t border-slate-200 bg-white px-5 py-3">
        <Button variant="outline" onClick={onCancel} disabled={saving}>Cancel</Button>
        <Button type="submit" loading={saving} leftIcon={<Save className="h-4 w-4" />}>
          {isEdit ? "Save changes" : "Create promotion"}
        </Button>
      </div>
    </form>
  );
}
