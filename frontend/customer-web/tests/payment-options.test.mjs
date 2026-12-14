import test from "node:test";
import assert from "node:assert/strict";
import { paymentOptions, availableMethod } from "../src/pages/Checkout/payment-options.mjs";
test("checkbox combinations control checkout options and selection", () => {
  for (const cod of [false, true]) for (const upi of [false, true]) {
    const settings = { cod_enabled: cod, upi_enabled: upi, upi_id: "store@example" };
    assert.deepEqual(paymentOptions(settings), { cod, upi });
    assert.equal(availableMethod(settings, "cod"), cod ? "cod" : upi ? "upi" : null);
    assert.equal(availableMethod(settings, "upi"), upi ? "upi" : cod ? "cod" : null);
  }
});
test("missing settings or UPI ID cannot override disabled switches", () => {
  assert.deepEqual(paymentOptions(null), { cod: false, upi: false });
  assert.equal(availableMethod(null, "cod"), null);
  assert.deepEqual(paymentOptions({ cod_enabled: false, upi_enabled: false, upi_id: "store@example" }), { cod: false, upi: false });
});
