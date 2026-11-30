// Indian mobile numbers: exactly 10 digits, the first digit 6-9. The server enforces the same rule
// (backend/app/core/security.py normalize_indian_mobile); this only helps people type it correctly.

export const PHONE_RE = /^[6-9][0-9]{9}$/;
export const isValidPhone = (value) => PHONE_RE.test(String(value || ""));

// What may stay in the box while typing: digits only, at most 10.
export const typedPhone = (value) => String(value || "").replace(/\D/g, "").slice(0, 10);

// Text that was PASTED may carry the country code or separators: "+91 98765 43210", "919876543210", "09876543210".
export function pastedPhone(text) {
  const compact = String(text || "").replace(/[ \-]/g, "");
  let digits = compact.replace(/\D/g, "");
  if (compact.startsWith("+91")) digits = digits.slice(2);
  else if (digits.length === 12 && digits.startsWith("91")) digits = digits.slice(2);
  else if (digits.length === 11 && digits.startsWith("0")) digits = digits.slice(1);
  return digits.slice(0, 10);
}

// A stored "+91XXXXXXXXXX" shows as the 10 digits the person would type. Other numbers are left as they are.
export const phoneForInput = (stored) => {
  const s = String(stored || "");
  return /^\+91[0-9]{10}$/.test(s) ? s.slice(3) : s;
};

// Props for the phone <input>, shared by sign-up and the profile screen.
export const phoneInputProps = (value, setValue) => ({
  type: "tel",
  inputMode: "numeric",
  autoComplete: "tel-national",
  maxLength: 10,
  value,
  onChange: (e) => setValue(typedPhone(e.target.value)),
  onPaste: (e) => {
    e.preventDefault();
    setValue(pastedPhone(e.clipboardData.getData("text")));
  },
});
