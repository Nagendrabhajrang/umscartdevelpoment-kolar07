// Explicit server switches are authoritative; missing settings fail closed.
export function paymentOptions(settings) {
  return { cod: settings?.cod_enabled === true, upi: settings?.upi_enabled === true };
}
export function availableMethod(settings, current) {
  const options = paymentOptions(settings);
  if (current && options[current]) return current;
  if (options.cod) return "cod";
  if (options.upi) return "upi";
  return null;
}
