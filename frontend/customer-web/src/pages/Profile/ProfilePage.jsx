import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { useCustomer } from "../../context/CustomerContext";
import { useNotification } from "../../context/NotificationContext";
import Input from "../../components/common/Input";
import Button from "../../components/common/Button";
import Modal from "../../components/common/Modal";
import Skeleton from "../../components/common/Skeleton";
import LetterAvatar from "../../components/common/LetterAvatar";
import { authService, storeSession } from "../../services/authService";
import {
  msg91RetryOtp,
  msg91SendOtp,
  msg91VerifyOtp,
} from "../../services/msg91Widget";
import { formatDate, resolvePersonName } from "../../utils/format";
import { validateProfile, isProfileValid } from "../../validations";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function maskEmail(email) {
  const clean = String(email || "").trim();
  if (!clean.includes("@")) return clean;
  const [local, domain] = clean.split("@");
  const visible = local.slice(0, Math.min(3, local.length));
  return `${visible}${"*".repeat(Math.max(1, local.length - visible.length))}@${domain}`;
}

/** Customer profile: email is primary login identity; name and mobile are editable; email updates via 2-stage OTP. */
export default function ProfilePage() {
  const { user, revalidate } = useAuth();
  const { profile, loading, refresh, saveProfile } = useCustomer();
  const { notify } = useNotification();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({ full_name: "", mobile_number: "" });
  const [saving, setSaving] = useState(false);
  const [fieldErrors, setFieldErrors] = useState({});
  const [emailModalOpen, setEmailModalOpen] = useState(false);

  const primaryEmail = profile?.email || user?.email || "";
  const currentMobile = profile?.mobile_number || user?.mobile_number || "";
  const currentName = profile?.full_name || "";
  const personName = resolvePersonName(currentName || user?.display_name || "", primaryEmail);

  const startEdit = () => {
    setFieldErrors({});
    setForm({
      full_name: currentName,
      mobile_number: currentMobile.replace(/^\+91/, ""),
    });
    setEditing(true);
  };

  const save = async () => {
    const problems = validateProfile(form);
    setFieldErrors(problems);
    if (!isProfileValid(problems)) return;

    const rawDigits = String(form.mobile_number || "")
      .replace(/\D/g, "")
      .replace(/^91(?=\d{10}$)/, "")
      .replace(/^0(?=\d{10}$)/, "");
    const payload = {
      full_name: form.full_name.trim(),
      mobile_number: rawDigits ? `+91${rawDigits}` : null,
    };

    setSaving(true);
    try {
      await saveProfile(payload);
      await refresh();
      notify.success("Profile updated");
      setEditing(false);
    } catch (e) {
      notify.error(e?.message || "Could not save your profile");
    } finally {
      setSaving(false);
    }
  };

  const closeEmailModal = useCallback(() => setEmailModalOpen(false), []);

  const handleEmailUpdated = async (updatedUser) => {
    if (updatedUser) {
      storeSession({ user: updatedUser });
    }
    await Promise.allSettled([revalidate({ silent: true }), refresh()]);
    setEmailModalOpen(false);
    notify.success("Email address updated successfully");
  };

  if (loading && !profile) {
    return (
      <div className="container-page py-6">
        <Skeleton className="h-32 w-full rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="container-page py-6 usm-page usm-profile">
      <header className="usm-page-hero usm-profile__hero">
        <span className="usm-page-hero__eyebrow" aria-hidden="true">YOUR ACCOUNT, YOUR WAY</span>
        <h1 className="text-2xl font-extrabold tracking-tight text-slate-900">My profile</h1>
        <p className="mt-1 text-sm text-slate-600">Your primary email login, mobile details, and account shortcuts.</p>
      </header>

      <div className="usm-profile__content mt-4 grid gap-4 lg:grid-cols-[1fr_320px]">
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex items-center gap-3.5">
            <LetterAvatar
              name={personName}
              email={primaryEmail}
              size={56}
              rounded="rounded-2xl"
            />
            <div className="min-w-0">
              <p className="truncate text-lg font-extrabold text-slate-900">
                {personName}
              </p>
              <p className="truncate text-xs text-slate-500">
                {primaryEmail || "No email on file"}
              </p>
            </div>
          </div>

          <dl className="mt-5 grid gap-3 sm:grid-cols-2">
            <Field
              label="Email (Primary login)"
              value={primaryEmail}
              badge={user?.is_email_verified || profile?.is_email_verified ? "Verified" : null}
              actionLabel="Change email"
              onAction={() => setEmailModalOpen(true)}
            />
            <Field label="Full name" value={currentName || "—"} />
            <Field label="Mobile number" value={currentMobile || "Add your mobile number"} />
            <Field
              label="Member since"
              value={profile?.created_at ? formatDate(profile.created_at) : "—"}
            />
          </dl>

          {editing ? (
            <div className="mt-5 space-y-3 border-t border-slate-100 pt-4">
              <div className="flex items-end gap-2">
                <div className="flex-1">
                  <Input
                    label="Email (Primary login)"
                    type="email"
                    value={primaryEmail}
                    disabled
                    hint="To update your login email, verify both your current and new email."
                  />
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  className="mb-[22px] shrink-0"
                  onClick={() => setEmailModalOpen(true)}
                >
                  Change email
                </Button>
              </div>
              <Input
                label="Full name"
                required
                value={form.full_name}
                error={fieldErrors.full_name}
                placeholder="Your full name"
                onChange={(e) => setForm((f) => ({ ...f, full_name: e.target.value }))}
              />
              <Input
                label="Mobile number"
                type="tel"
                inputMode="numeric"
                value={form.mobile_number}
                error={fieldErrors.mobile_number}
                placeholder="10-digit mobile number (for delivery updates)"
                onChange={(e) => setForm((f) => ({ ...f, mobile_number: e.target.value }))}
              />
              <div className="flex gap-2">
                <Button onClick={save} loading={saving}>Save changes</Button>
                <Button variant="secondary" onClick={() => setEditing(false)}>Cancel</Button>
              </div>
            </div>
          ) : (
            <div className="mt-5 flex flex-wrap gap-2">
              <Button variant="secondary" onClick={startEdit}>
                Edit details
              </Button>
              <Button variant="secondary" onClick={() => setEmailModalOpen(true)}>
                Change email
              </Button>
            </div>
          )}
        </div>

        <aside className="space-y-2.5">
          {[
            ["/orders", "My orders", "Track and reorder"],
            ["/addresses", "Saved addresses", "Manage delivery locations"],
            ["/wishlist", "Wishlist", "Products you saved"],
            ["/help", "Help & contact", "Talk to the store"],
          ].map(([to, title, sub]) => (
            <Link
              key={to}
              to={to}
              className="block rounded-xl border border-slate-200 bg-white px-4 py-3 transition hover:border-brand-300"
            >
              <p className="text-sm font-bold text-slate-900">{title}</p>
              <p className="text-xs text-slate-500">{sub}</p>
            </Link>
          ))}
        </aside>
      </div>

      <ChangeEmailModal
        open={emailModalOpen}
        currentEmail={primaryEmail}
        onClose={closeEmailModal}
        onSuccess={handleEmailUpdated}
      />
    </div>
  );
}

function Field({ label, value, badge = null, actionLabel = null, onAction = null }) {
  return (
    <div>
      <dt className="text-[11px] font-bold uppercase tracking-wide text-slate-400">{label}</dt>
      <dd className="mt-0.5 flex flex-wrap items-center gap-1.5 text-sm text-slate-800">
        <span className="break-all">{value || "—"}</span>
        {badge ? (
          <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
            {badge}
          </span>
        ) : null}
        {actionLabel && onAction ? (
          <button
            type="button"
            onClick={onAction}
            className="text-xs font-semibold text-brand-700 hover:underline"
          >
            {actionLabel}
          </button>
        ) : null}
      </dd>
    </div>
  );
}

const STEPS = [
  { key: "old-email", label: "Current email" },
  { key: "old-otp", label: "Verify current" },
  { key: "new-email", label: "New email" },
  { key: "new-otp", label: "Verify new" },
];

/**
 * 4-stage authenticated email change popup:
 *   1. Enter old email -> send OTP to old email
 *   2. Verify OTP sent to old email -> receive signed change_token
 *   3. Enter new email -> send OTP to new email
 *   4. Verify OTP sent to new email -> replace account email
 */
function ChangeEmailModal({ open, currentEmail, onClose, onSuccess }) {
  const [step, setStep] = useState("old-email");
  const [oldEmail, setOldEmail] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [code, setCode] = useState("");
  const [changeToken, setChangeToken] = useState("");
  const [provider, setProvider] = useState("local");
  const [otpLength, setOtpLength] = useState(6);
  const [msg91ReqId, setMsg91ReqId] = useState(null);
  const [devOtp, setDevOtp] = useState(null);
  const [emailHint, setEmailHint] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!open) return;
    setStep("old-email");
    setOldEmail("");
    setNewEmail("");
    setCode("");
    setChangeToken("");
    setProvider("local");
    setOtpLength(6);
    setMsg91ReqId(null);
    setDevOtp(null);
    setEmailHint("");
    setCooldown(0);
    setBusy(false);
    setError("");
    setNotice("");
  }, [open]);

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const id = setInterval(() => {
      setCooldown((c) => (c > 1 ? c - 1 : 0));
    }, 1000);
    return () => clearInterval(id);
  }, [cooldown]);

  const expectedOtpLength = provider === "msg91" ? otpLength || 4 : 6;
  const currentStepIndex = STEPS.findIndex((s) => s.key === step);

  const handleClose = useCallback(() => {
    if (busy) return;
    onClose?.();
  }, [busy, onClose]);

  /* Step 1: Send OTP to current (old) email */
  const handleSendOldOtp = async (e) => {
    e.preventDefault();
    setError("");
    setNotice("");
    const cleaned = oldEmail.trim().toLowerCase();
    if (!EMAIL_RE.test(cleaned)) {
      setError("Enter a valid email address.");
      return;
    }
    if (currentEmail && cleaned !== currentEmail.trim().toLowerCase()) {
      setError("Entered email does not match your current registered email.");
      return;
    }

    setBusy(true);
    try {
      const data = await authService.emailChangeSendOldOtp(cleaned);
      if (data?.provider === "msg91") {
        const target = data.msg91_identifier || cleaned;
        const widgetRes = await msg91SendOtp(target);
        setProvider("msg91");
        setOtpLength(Number(widgetRes?.otpLength || data?.otp_length) || 4);
        setMsg91ReqId(widgetRes?.reqId || null);
        setDevOtp(null);
      } else {
        setProvider("local");
        setOtpLength(6);
        setMsg91ReqId(null);
        setDevOtp(data?.dev_otp || null);
      }
      setEmailHint(data?.email_hint || maskEmail(cleaned));
      setCooldown(data?.resend_cooldown_seconds ?? 60);
      setCode("");
      setStep("old-otp");
    } catch (err) {
      setError(err?.message || "Could not send verification code to your current email.");
      if (err?.details?.retry_after_seconds) {
        setCooldown(err.details.retry_after_seconds);
      }
    } finally {
      setBusy(false);
    }
  };

  /* Step 2: Verify OTP sent to current (old) email */
  const handleVerifyOldOtp = async (e) => {
    e.preventDefault();
    setError("");
    setNotice("");
    if (code.length < expectedOtpLength) {
      setError(`Enter the ${expectedOtpLength}-digit verification code.`);
      return;
    }

    setBusy(true);
    try {
      const cleaned = oldEmail.trim().toLowerCase();
      let res;
      if (provider === "msg91") {
        const { accessToken } = await msg91VerifyOtp(code, msg91ReqId);
        res = await authService.emailChangeVerifyOldOtp(cleaned, code, accessToken);
      } else {
        res = await authService.emailChangeVerifyOldOtp(cleaned, code);
      }
      setChangeToken(res.change_token);
      setCode("");
      setDevOtp(null);
      setCooldown(0);
      setNotice("Current email verified. Now enter your new email address.");
      setStep("new-email");
    } catch (err) {
      setCode("");
      setError(err?.message || "Invalid or expired verification code.");
    } finally {
      setBusy(false);
    }
  };

  /* Step 3: Send OTP to new email */
  const handleSendNewOtp = async (e) => {
    e.preventDefault();
    setError("");
    setNotice("");
    const cleanedNew = newEmail.trim().toLowerCase();
    if (!EMAIL_RE.test(cleanedNew)) {
      setError("Enter a valid new email address.");
      return;
    }
    if (cleanedNew === oldEmail.trim().toLowerCase()) {
      setError("Enter a new email address different from your current email.");
      return;
    }

    setBusy(true);
    try {
      const data = await authService.emailChangeSendNewOtp(changeToken, cleanedNew);
      if (data?.provider === "msg91") {
        const target = data.msg91_identifier || cleanedNew;
        const widgetRes = await msg91SendOtp(target);
        setProvider("msg91");
        setOtpLength(Number(widgetRes?.otpLength || data?.otp_length) || 4);
        setMsg91ReqId(widgetRes?.reqId || null);
        setDevOtp(null);
      } else {
        setProvider("local");
        setOtpLength(6);
        setMsg91ReqId(null);
        setDevOtp(data?.dev_otp || null);
      }
      setEmailHint(data?.email_hint || maskEmail(cleanedNew));
      setCooldown(data?.resend_cooldown_seconds ?? 60);
      setCode("");
      setStep("new-otp");
    } catch (err) {
      setError(err?.message || "Could not send verification code to the new email.");
      if (err?.details?.retry_after_seconds) {
        setCooldown(err.details.retry_after_seconds);
      }
    } finally {
      setBusy(false);
    }
  };

  /* Step 4: Verify OTP sent to new email -> replace email */
  const handleVerifyNewOtp = async (e) => {
    e.preventDefault();
    setError("");
    setNotice("");
    if (code.length < expectedOtpLength) {
      setError(`Enter the ${expectedOtpLength}-digit verification code.`);
      return;
    }

    setBusy(true);
    try {
      const cleanedNew = newEmail.trim().toLowerCase();
      let res;
      if (provider === "msg91") {
        const { accessToken } = await msg91VerifyOtp(code, msg91ReqId);
        res = await authService.emailChangeVerifyNewOtp(
          changeToken,
          cleanedNew,
          code,
          accessToken,
        );
      } else {
        res = await authService.emailChangeVerifyNewOtp(changeToken, cleanedNew, code);
      }
      await onSuccess?.(res?.user);
    } catch (err) {
      setCode("");
      setError(err?.message || "Invalid or expired verification code.");
    } finally {
      setBusy(false);
    }
  };

  /* Resend handler for either OTP step */
  const handleResend = async () => {
    if (cooldown > 0 || busy) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      if (step === "old-otp") {
        const cleaned = oldEmail.trim().toLowerCase();
        const data = await authService.emailChangeSendOldOtp(cleaned);
        if (data?.provider === "msg91" || provider === "msg91") {
          const target = data?.msg91_identifier || cleaned;
          const widgetRes = msg91ReqId
            ? await msg91RetryOtp(msg91ReqId, target, "3")
            : await msg91SendOtp(target);
          setMsg91ReqId(widgetRes?.reqId || msg91ReqId);
          setDevOtp(null);
        } else {
          setDevOtp(data?.dev_otp || null);
        }
        setCooldown(data?.resend_cooldown_seconds ?? 60);
      } else if (step === "new-otp") {
        const cleanedNew = newEmail.trim().toLowerCase();
        const data = await authService.emailChangeSendNewOtp(changeToken, cleanedNew);
        if (data?.provider === "msg91" || provider === "msg91") {
          const target = data?.msg91_identifier || cleanedNew;
          const widgetRes = msg91ReqId
            ? await msg91RetryOtp(msg91ReqId, target, "3")
            : await msg91SendOtp(target);
          setMsg91ReqId(widgetRes?.reqId || msg91ReqId);
          setDevOtp(null);
        } else {
          setDevOtp(data?.dev_otp || null);
        }
        setCooldown(data?.resend_cooldown_seconds ?? 60);
      }
      setCode("");
      setNotice("A new verification code has been sent.");
    } catch (err) {
      setError(err?.message || "Could not resend verification code.");
      if (err?.details?.retry_after_seconds) {
        setCooldown(err.details.retry_after_seconds);
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={handleClose} title="Change email address" size="md">
      <div className="space-y-4">
        {/* Progress indicator */}
        <ol className="grid grid-cols-4 gap-1.5 text-center text-[11px] font-semibold">
          {STEPS.map((s, idx) => {
            const done = idx < currentStepIndex;
            const active = idx === currentStepIndex;
            return (
              <li
                key={s.key}
                className={`rounded-lg px-2 py-1.5 ${
                  active
                    ? "bg-brand-600 text-white"
                    : done
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-slate-100 text-slate-500"
                }`}
              >
                {idx + 1}. {s.label}
              </li>
            );
          })}
        </ol>

        {error ? (
          <p
            role="alert"
            className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700"
          >
            {error}
          </p>
        ) : null}

        {notice ? (
          <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-700">
            {notice}
          </p>
        ) : null}

        {step === "old-email" ? (
          <form onSubmit={handleSendOldOtp} className="space-y-4">
            <p className="text-xs text-slate-600">
              First, enter your current email address. We will send a verification code to confirm
              it belongs to you before allowing a new email.
            </p>
            <Input
              key="old-email-input"
              label="Current email address"
              type="email"
              required
              autoFocus
              autoComplete="email"
              value={oldEmail}
              placeholder="you@example.com"
              hint={currentEmail ? `Registered email: ${maskEmail(currentEmail)}` : undefined}
              onChange={(e) => {
                setOldEmail(e.target.value);
                setError("");
              }}
            />
            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="secondary" onClick={handleClose} disabled={busy}>
                Cancel
              </Button>
              <Button type="submit" loading={busy}>
                Send OTP to current email
              </Button>
            </div>
          </form>
        ) : null}

        {step === "old-otp" ? (
          <form onSubmit={handleVerifyOldOtp} className="space-y-4">
            <p className="text-xs text-slate-600">
              Enter the {expectedOtpLength}-digit code sent to{" "}
              <span className="font-semibold text-slate-900">{emailHint || oldEmail}</span>.
            </p>
            <Input
              key="old-otp-input"
              label={`${expectedOtpLength}-digit code (current email)`}
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              required
              value={code}
              placeholder={"•".repeat(expectedOtpLength)}
              onChange={(e) => {
                setCode(e.target.value.replace(/\D/g, "").slice(0, expectedOtpLength));
                setError("");
              }}
            />
            {devOtp ? (
              <p className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                <span className="font-bold uppercase tracking-wide text-slate-500">Dev mode</span> — code{" "}
                <span className="font-mono text-sm font-bold text-slate-900">{devOtp}</span>
              </p>
            ) : null}
            <div className="flex items-center justify-between text-xs">
              <button
                type="button"
                onClick={() => {
                  setStep("old-email");
                  setCode("");
                  setError("");
                  setNotice("");
                }}
                className="font-semibold text-slate-600 hover:text-slate-900"
              >
                ← Re-enter current email
              </button>
              <button
                type="button"
                disabled={cooldown > 0 || busy}
                onClick={handleResend}
                className="font-semibold text-brand-700 hover:underline disabled:cursor-not-allowed disabled:text-slate-400"
              >
                {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}
              </button>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="secondary" onClick={handleClose} disabled={busy}>
                Cancel
              </Button>
              <Button type="submit" loading={busy} disabled={code.length < expectedOtpLength}>
                Verify current email
              </Button>
            </div>
          </form>
        ) : null}

        {step === "new-email" ? (
          <form onSubmit={handleSendNewOtp} className="space-y-4">
            <p className="text-xs text-slate-600">
              Enter your new email address. Your account email will only be replaced after you
              verify the code sent to this new email.
            </p>
            <Input
              key="new-email-input"
              label="New email address"
              type="email"
              required
              autoFocus
              autoComplete="email"
              value={newEmail}
              placeholder="new.email@example.com"
              onChange={(e) => {
                setNewEmail(e.target.value);
                setError("");
              }}
            />
            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="secondary" onClick={handleClose} disabled={busy}>
                Cancel
              </Button>
              <Button type="submit" loading={busy}>
                Send OTP to new email
              </Button>
            </div>
          </form>
        ) : null}

        {step === "new-otp" ? (
          <form onSubmit={handleVerifyNewOtp} className="space-y-4">
            <p className="text-xs text-slate-600">
              Enter the {expectedOtpLength}-digit code sent to{" "}
              <span className="font-semibold text-slate-900">{emailHint || newEmail}</span> to
              finish replacing your email address.
            </p>
            <Input
              key="new-otp-input"
              label={`${expectedOtpLength}-digit code (new email)`}
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              required
              value={code}
              placeholder={"•".repeat(expectedOtpLength)}
              onChange={(e) => {
                setCode(e.target.value.replace(/\D/g, "").slice(0, expectedOtpLength));
                setError("");
              }}
            />
            {devOtp ? (
              <p className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                <span className="font-bold uppercase tracking-wide text-slate-500">Dev mode</span> — code{" "}
                <span className="font-mono text-sm font-bold text-slate-900">{devOtp}</span>
              </p>
            ) : null}
            <div className="flex items-center justify-between text-xs">
              <button
                type="button"
                onClick={() => {
                  setStep("new-email");
                  setCode("");
                  setError("");
                  setNotice("");
                }}
                className="font-semibold text-slate-600 hover:text-slate-900"
              >
                ← Change new email
              </button>
              <button
                type="button"
                disabled={cooldown > 0 || busy}
                onClick={handleResend}
                className="font-semibold text-brand-700 hover:underline disabled:cursor-not-allowed disabled:text-slate-400"
              >
                {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}
              </button>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="secondary" onClick={handleClose} disabled={busy}>
                Cancel
              </Button>
              <Button type="submit" loading={busy} disabled={code.length < expectedOtpLength}>
                Verify &amp; update email
              </Button>
            </div>
          </form>
        ) : null}
      </div>
    </Modal>
  );
}
