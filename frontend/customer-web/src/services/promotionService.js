import { get } from "./api";

export const promotionService = {
  getAvailableCoupons: async () => {
    const data = await get("/promotions/coupons/available/");
    return Array.isArray(data) ? data : data?.results ?? [];
  },
  getActiveOffers: async () => {
    const data = await get("/promotions/active-offers/");
    return Array.isArray(data) ? data : data?.results ?? [];
  },
};

export default promotionService;
