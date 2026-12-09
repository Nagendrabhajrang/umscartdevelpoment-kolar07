import { useStore } from "../../context/StoreContext";

/** Shown when the API reports the store is closed or observing a holiday today. */
export default function StoreClosedBanner() {
  const { settings } = useStore();
  if (!settings) return null;

  const isClosed = settings.is_store_open === false;
  const holiday = settings.today_holiday;

  if (!isClosed && !holiday) return null;

  const message = isClosed
    ? settings.maintenance_message ||
      "The store is closed right now. You can browse, but orders are paused."
    : `We are closed today (${holiday.reason || "Store holiday"}). You can browse, and place your order once we reopen.`;

  return (
    <div className="bg-amber-500 px-4 py-2 text-center text-sm font-semibold text-amber-950">
      {message}
    </div>
  );
}
