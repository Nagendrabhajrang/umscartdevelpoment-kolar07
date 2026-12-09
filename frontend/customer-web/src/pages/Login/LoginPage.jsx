import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import Button from "../../components/common/Button";
import { useAuth } from "../../context/AuthContext";
import { useNotification } from "../../context/NotificationContext";
import {
  ensureMsg91Initialized,
  fetchOtpWidgetConfig,
  getMsg91OtpLength,
  msg91RetryOtp,
  msg91SendOtp,
  msg91VerifyOtp,
} from "../../services/msg91Widget";

/**
 * Customer sign-in: email address (primary login identity), then a 4-digit Email OTP.
 *
 * Two steps, one screen - the code step replaces the form body so the email
 * typed in step one is preserved. Mobile number details are still kept on the
 * customer profile and delivery addresses.
 */

const RESEND_SECONDS = 60;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function normaliseEmail(value) {
  return String(value || "").trim().toLowerCase();
}

function maskEmail(email) {
  const clean = normaliseEmail(email);
  const [local, domain] = clean.split("@");
  if (!local || !domain) return clean;
  if (local.length <= 2) return `${local[0] || ""}***@${domain}`;
  return `${local.slice(0, 2)}***@${domain}`;
}

export default function LoginPage() {
  const { sendOtp, resendOtp, verifyOtp, isAuthenticated, sessionLost, user } = useAuth();
  const { notify } = useNotification();
  const navigate = useNavigate();
  const location = useLocation();

  const [step, setStep] = useState("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [emailHint, setEmailHint] = useState("");
  const [devCode, setDevCode] = useState(null);
  const [otpProvider, setOtpProvider] = useState("msg91");
  const [otpLength, setOtpLength] = useState(4);
  const [msg91ReqId, setMsg91ReqId] = useState(null);
  const [msg91Identifier, setMsg91Identifier] = useState("");
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);
  const [cooldown, setCooldown] = useState(0);

  const codeRef = useRef(null);
  const cleanedEmail = normaliseEmail(email);
  const valid = EMAIL_RE.test(cleanedEmail);

  const cameFromCheckout = location.state?.reason === "checkout";
  const fromState = location.state?.from;
  const redirectTo = fromState
    ? `${fromState.pathname ?? "/"}${fromState.search ?? ""}`
    : "/";

  const cartCount = location.state?.cartCount ?? 0;

  const finishing = useRef(false);
  const finish = useCallback(() => {
    if (finishing.current) return;
    finishing.current = true;

    const hasFirstOrderFree = Boolean(user?.first_order_free_delivery);
    notify.success(
      hasFirstOrderFree
        ? cameFromCheckout
          ? "Signed in! Free delivery applied on your first order."
          : "Welcome! Free delivery unlocked on your first order."
        : cameFromCheckout
          ? "Signed in. Your cart is waiting at checkout."
          : "Signed in.",
    );
    navigate(redirectTo, {
      replace: true,
      state: location.state?.welcome ?? { justSignedIn: true },
    });
  }, [navigate, redirectTo, location.state, notify, cameFromCheckout, user]);

  useEffect(() => {
    if (!isAuthenticated) return;
    finish();
  }, [isAuthenticated, finish]);

  // Resend timer.
  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const timer = window.setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  useEffect(() => {
    let active = true;
    fetchOtpWidgetConfig().then((cfg) => {
      if (!active) return;
      if (!cfg?.enabled) {
        setOtpProvider("local");
        setOtpLength(cfg?.otpLength || 6);
        return;
      }
      setOtpProvider("msg91");
      setOtpLength(cfg.otpLength || 4);
      ensureMsg91Initialized()
        .then((liveCfg) => {
          if (active && liveCfg?.otpLength) setOtpLength(liveCfg.otpLength);
        })
        .catch(() => {});
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (step === "code") codeRef.current?.focus();
  }, [step]);

  const handleSend = async (event) => {
    event?.preventDefault?.();
    if (!valid) {
      setError("Enter a valid email address.");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const data = await sendOtp(cleanedEmail);
      setEmailHint(data?.email_hint || maskEmail(cleanedEmail));
      if (data?.provider === "msg91") {
        const identifier = data?.msg91_identifier || cleanedEmail;
        const widgetRes = await msg91SendOtp(identifier);
        setOtpProvider("msg91");
        setOtpLength(widgetRes?.otpLength || data?.otp_length || getMsg91OtpLength() || 4);
        setMsg91Identifier(identifier);
        setMsg91ReqId(widgetRes?.reqId || null);
        setDevCode(null);
        if (widgetRes?.autoAccessToken) {
          await verifyOtp(cleanedEmail, "", {
            msg91AccessToken: widgetRes.autoAccessToken,
          });
          return;
        }
      } else {
        setOtpProvider("local");
        setOtpLength(6);
        setMsg91ReqId(null);
        setDevCode(data?.dev_otp || null);
      }
      setStep("code");
      setCooldown(data?.resend_cooldown_seconds ?? RESEND_SECONDS);
    } catch (e) {
      setError(e?.message || "Could not send the verification code. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const expectedOtpLength = otpProvider === "msg91" ? otpLength || 4 : 6;
  const minRequiredLength = otpProvider === "msg91" ? 4 : 6;

  const handleVerify = async (event) => {
    event?.preventDefault?.();
    if (code.length < minRequiredLength) {
      setError(`Enter the ${expectedOtpLength}-digit code.`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (otpProvider === "msg91") {
        const { accessToken } = await msg91VerifyOtp(code, msg91ReqId);
        await verifyOtp(cleanedEmail, code, { msg91AccessToken: accessToken });
      } else {
        await verifyOtp(cleanedEmail, code);
      }
    } catch (e) {
      setCode("");
      setError(
        e?.code === "session_cookie_blocked"
          ? "The code was right, but this browser refused to keep the sign-in session. Your cart is still saved here. Allow cookies and site data for this site, then try again."
          : e?.message || "That code did not work. Try again.",
      );
      if (e?.code !== "session_cookie_blocked") codeRef.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  const handleResend = async () => {
    if (cooldown > 0) return;
    setBusy(true);
    setError(null);
    try {
      const data = await resendOtp(cleanedEmail);
      if (data?.provider === "msg91" || otpProvider === "msg91") {
        const identifier =
          data?.msg91_identifier || msg91Identifier || cleanedEmail;
        const widgetRes = msg91ReqId
          ? await msg91RetryOtp(msg91ReqId, identifier)
          : await msg91SendOtp(identifier);
        setMsg91ReqId(widgetRes?.reqId || msg91ReqId);
        setDevCode(null);
      } else {
        setDevCode(data?.dev_otp || null);
      }
      setCode("");
      setCooldown(data?.resend_cooldown_seconds ?? RESEND_SECONDS);
      setNotice("A new code has been sent to your email.");
    } catch (e) {
      setError(e?.message || "Could not resend the code.");
      if (e?.details?.retry_after_seconds) setCooldown(e.details.retry_after_seconds);
    } finally {
      setBusy(false);
    }
  };

  const backToEmail = () => {
    setStep("email");
    setCode("");
    setError(null);
    setNotice(null);
    setDevCode(null);
    setMsg91ReqId(null);
  };

  return (
    <div className="container-page py-10">
      <div className="mx-auto w-full max-w-md">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="mb-6 flex items-center gap-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand-600 text-lg font-black text-white">
              U
            </span>
            <div>
              <h1 className="text-xl font-extrabold tracking-tight text-slate-900">
                {step === "email" ? "Sign in to USM Mart" : "Enter your code"}
              </h1>
              <p className="text-xs text-slate-500">
                {step === "email"
                  ? `We'll email you a ${expectedOtpLength}-digit code - no password needed.`
                  : `Sent to ${emailHint || maskEmail(cleanedEmail)}`}
              </p>
            </div>
          </div>

          {/* Arriving from checkout: say why, and promise the basket is safe. */}
          {cameFromCheckout && step === "email" ? (
            <div className="mb-4 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-3">
              <p className="text-sm font-bold text-brand-900">
                Login to continue with your order
              </p>
              <p className="mt-0.5 text-xs font-medium text-brand-800">
                {cartCount > 0
                  ? `Your ${cartCount} item${cartCount === 1 ? "" : "s"} ${
                      cartCount === 1 ? "is" : "are"
                    } safe — they will be here when you come back.`
                  : "Your cart is safe and will be here when you come back."}
              </p>
            </div>
          ) : null}

          {sessionLost && step === "email" ? (
            <p className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
              Your session ended. Please sign in again to continue.
            </p>
          ) : null}

          {step === "email" ? (
            <form onSubmit={handleSend} noValidate>
              <label
                htmlFor="email"
                className="mb-1.5 block text-xs font-semibold text-slate-700"
              >
                Email address
              </label>
              <input
                id="email"
                name="email"
                type="email"
                inputMode="email"
                autoComplete="email"
                autoFocus
                placeholder="you@example.com"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  setError(null);
                }}
                maxLength={254}
                aria-invalid={error ? "true" : undefined}
                className={`h-11 w-full min-w-0 rounded-xl border bg-white px-3.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 ${
                  error ? "border-rose-400" : "border-slate-300"
                }`}
              />

              {error ? (
                <p className="mt-2 text-xs font-medium text-rose-600" role="alert">
                  {error}
                </p>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  New here? An account is created automatically with your email.
                </p>
              )}

              <Button
                type="submit"
                size="lg"
                fullWidth
                className="mt-5"
                loading={busy}
                disabled={busy || !valid}
              >
                Send code
              </Button>
            </form>
          ) : (
            <form onSubmit={handleVerify} noValidate>
              <label
                htmlFor="otp"
                className="mb-1.5 block text-xs font-semibold text-slate-700"
              >
                {`${expectedOtpLength}-digit code`}
              </label>
              <input
                id="otp"
                name="otp"
                ref={codeRef}
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder={"•".repeat(expectedOtpLength)}
                value={code}
                onChange={(e) => {
                  setCode(
                    e.target.value.replace(/\D/g, "").slice(0, expectedOtpLength),
                  );
                  setError(null);
                }}
                maxLength={expectedOtpLength}
                aria-invalid={error ? "true" : undefined}
                className={`h-14 w-full rounded-xl border bg-white text-center text-2xl font-bold tracking-[0.5em] text-slate-900 placeholder:tracking-[0.3em] placeholder:text-slate-300 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 ${
                  error ? "border-rose-400" : "border-slate-300"
                }`}
              />

              {error ? (
                <p className="mt-2 text-xs font-medium text-rose-600" role="alert">
                  {error}
                </p>
              ) : notice ? (
                <p className="mt-2 text-xs font-medium text-emerald-700">{notice}</p>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  Check your inbox (and Spam folder). The code expires in 5 minutes.
                </p>
              )}

              {otpProvider !== "msg91" && devCode ? (
                <p className="mt-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                  <span className="font-bold uppercase tracking-wide text-slate-500">
                    Dev mode
                  </span>{" "}
                  — your code is{" "}
                  <span className="font-mono text-sm font-bold text-slate-900">
                    {devCode}
                  </span>
                  .
                </p>
              ) : null}

              <Button
                type="submit"
                size="lg"
                fullWidth
                className="mt-5"
                loading={busy}
                disabled={busy || code.length < minRequiredLength}
              >
                Verify and sign in
              </Button>

              <div className="mt-4 flex items-center justify-between text-xs">
                <button
                  type="button"
                  onClick={backToEmail}
                  className="font-semibold text-slate-600 hover:text-slate-900"
                >
                  Change email
                </button>
                <button
                  type="button"
                  onClick={handleResend}
                  disabled={cooldown > 0 || busy}
                  className="font-semibold text-brand-700 hover:text-brand-800 disabled:cursor-not-allowed disabled:text-slate-400"
                >
                  {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}
                </button>
              </div>
            </form>
          )}
        </div>

        <p className="mt-5 text-center text-xs text-slate-500">
          Looking for the store?{" "}
          <Link to="/" className="font-semibold text-brand-700 hover:text-brand-800">
            Continue browsing
          </Link>
        </p>
      </div>
    </div>
  );
}
