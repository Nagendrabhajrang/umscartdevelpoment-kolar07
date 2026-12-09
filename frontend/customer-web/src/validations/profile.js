/** Profile edits - full name and optional 10-digit Indian mobile number. */

function normaliseIndianDigits(value) {
  return String(value || "")
    .replace(/\D/g, "")
    .replace(/^91(?=\d{10}$)/, "")
    .replace(/^0(?=\d{10}$)/, "");
}

export function validateProfile(values) {
  const errors = {};
  if (!values.full_name || !values.full_name.trim()) {
    errors.full_name = "Enter your name";
  } else if (values.full_name.trim().length < 2) {
    errors.full_name = "That name looks too short";
  }

  const rawMobile = String(values.mobile_number || "").trim();
  if (rawMobile) {
    const digits = normaliseIndianDigits(rawMobile);
    if (!/^[6-9]\d{9}$/.test(digits)) {
      errors.mobile_number = "Enter a valid 10-digit Indian mobile number";
    }
  }
  return errors;
}

export const isProfileValid = (errors) => Object.keys(errors).length === 0;
