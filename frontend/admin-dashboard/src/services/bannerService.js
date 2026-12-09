import { get, getPaginated, post, patch, del, postMultipart } from "./api";

export const bannerService = {
  list: (params) => getPaginated("/banners/", params),
  get: (id) => get(`/banners/${id}/`),
  live: () => get("/banners/live/"),
  create: (payload) => postMultipart("/banners/", payload),
  update: (id, payload) =>
    payload?.image instanceof File || payload?.mobile_image instanceof File
      ? postMultipart(`/banners/${id}/`, payload, "patch")
      : patch(`/banners/${id}/`, payload),
  remove: (id) => del(`/banners/${id}/`),
  toggle: (id, isActive) =>
    post(`/banners/${id}/toggle/`, isActive === undefined ? {} : { is_active: isActive }),
};

export default bannerService;
