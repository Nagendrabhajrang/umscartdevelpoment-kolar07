import { get, getPaginated, post, patch, del, postMultipart } from "./api";

/** Multipart forms need the nested weight list encoded as JSON. */
function prepareProductPayload(payload) {
  if (!(payload.image instanceof File)) return payload;
  const fields = { ...payload };
  if (fields.weight_options && typeof fields.weight_options !== "string") {
    fields.weight_options = JSON.stringify(fields.weight_options);
  }
  return fields;
}

/**
 * Categories, products and product images - full admin CRUD.
 * Every function maps to a documented endpoint; nothing is invented.
 */
export const catalogService = {
  /* ---------------- Categories ---------------- */
  getCategories: (params) => getPaginated("/catalog/categories/", params),
  getAllCategories: async (params) => {
    const page = await getPaginated("/catalog/categories/", { page_size: 200, ...params });
    return page.results;
  },
  getCategoryTree: async () => {
    const data = await get("/catalog/categories/tree/");
    return Array.isArray(data) ? data : data?.results ?? [];
  },
  getCategory: (id) => get(`/catalog/categories/${id}/`),
  createCategory: (payload) =>
    payload.image instanceof File ? postMultipart("/catalog/categories/", payload) : post("/catalog/categories/", payload),
  /** `image` may be a File - switches to multipart automatically. */
  updateCategory: (id, payload) =>
    payload.image instanceof File ? postMultipart(`/catalog/categories/${id}/`, payload, "patch") : patch(`/catalog/categories/${id}/`, payload),
  deleteCategory: (id) => del(`/catalog/categories/${id}/?confirm=true`),

  /* ---------------- Products ---------------- */
  getProducts: (params) => getPaginated("/catalog/products/", params),
  getProduct: (id) => get(`/catalog/products/${id}/`),
  createProduct: (payload) => {
    const fields = prepareProductPayload(payload);
    return fields.image instanceof File
      ? postMultipart("/catalog/products/", fields)
      : post("/catalog/products/", fields);
  },
  updateProduct: (id, payload) => {
    const fields = prepareProductPayload(payload);
    return fields.image instanceof File
      ? postMultipart(`/catalog/products/${id}/`, fields, "patch")
      : patch(`/catalog/products/${id}/`, fields);
  },
  deleteProduct: (id) => del(`/catalog/products/${id}/`),
  setProductStatus: (id, status) => post(`/catalog/products/${id}/status/`, { status }),
  getProductImages: (productId) => get(`/catalog/products/${productId}/images/`),

  /* ---------------- Product quantity options (500 g / 1 kg …) ---------------- */
  getVariants: (productId) =>
    getPaginated("/catalog/product-variants/", { product: productId, page_size: 100 }),
  createVariant: (payload) => post("/catalog/product-variants/", payload),
  updateVariant: (id, payload) => patch(`/catalog/product-variants/${id}/`, payload),
  deleteVariant: (id) => del(`/catalog/product-variants/${id}/`),

  /* ---------------- Product images ---------------- */
  listImages: (params) => getPaginated("/catalog/product-images/", params),
  createImage: (payload) => postMultipart("/catalog/product-images/", payload),
  createImageForProduct: (payload) => postMultipart("/catalog/product-images/", payload),
  updateImage: (id, payload) =>
    payload.image instanceof File ? postMultipart(`/catalog/product-images/${id}/`, payload, "patch") : patch(`/catalog/product-images/${id}/`, payload),
  deleteImage: (id) => del(`/catalog/product-images/${id}/`),
};

export default catalogService;
