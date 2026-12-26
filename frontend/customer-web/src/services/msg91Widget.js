/**
 * MSG91 OTP Widget client integration.
 *
 * Implements MSG91's dual-CDN loader (`verify.msg91.com` -> `verify.phone91.com`)
 * with `exposeMethods: true` (and no `captchaRenderId`, keeping MSG91's
 * invisible headless hCaptcha active and avoiding unintended `requestVariables`).
 *
 * Widget ID: "366c63683665373437363832"
 */

import { secureFetch } from "../routing/secureUrlClient";

const DEFAULT_WIDGET_ID =
  import.meta.env.VITE_MSG91_WIDGET_ID || "366c63683665373437363832";
const DEFAULT_TOKEN_AUTH =
  import.meta.env.VITE_MSG91_TOKEN_AUTH || "594203Tx4pzR34yG6b1645a3P1";
const DEFAULT_SCRIPT_URLS = [
  "https://verify.msg91.com/otp-provider.js",
  "https://verify.phone91.com/otp-provider.js",
];

let cachedConfig = null;
let configPromise = null;
let scriptLoadPromise = null;
let initializedSignature = null;
let widgetInstance = null;

function isPlaceholderToken(token) {
  const t = String(token || "").trim().toLowerCase();
  return !t || t === "{token}" || t === "<token>" || t === "your-token-auth";
}

/**
 * Fetch widget configuration from the backend (`/api/auth/otp-widget/config/`),
 * falling back to Vite environment variables when present.
 */
export async function fetchOtpWidgetConfig() {
  if (cachedConfig) return cachedConfig;
  if (configPromise) return configPromise;

  configPromise = secureFetch("/api/auth/otp-widget/config/", {
    method: "GET",
    credentials: "include",
    cache: "no-store",
  })
    .then(async (res) => {
      if (!res.ok) return null;
      return res.json();
    })
    .catch(() => null)
    .then((serverCfg) => {
      const widgetId = serverCfg?.widget_id || DEFAULT_WIDGET_ID;
      const tokenAuth = !isPlaceholderToken(serverCfg?.token_auth)
        ? serverCfg.token_auth
        : !isPlaceholderToken(DEFAULT_TOKEN_AUTH)
          ? DEFAULT_TOKEN_AUTH
          : "";
      const scriptUrls =
        Array.isArray(serverCfg?.script_urls) && serverCfg.script_urls.length > 0
          ? serverCfg.script_urls
          : DEFAULT_SCRIPT_URLS;
      const enabled =
        serverCfg && typeof serverCfg.enabled === "boolean"
          ? Boolean(serverCfg.enabled && widgetId && tokenAuth)
          : Boolean(widgetId && tokenAuth);
      const otpLength = Number(serverCfg?.otp_length) || (enabled ? 4 : 6);

      cachedConfig = {
        provider: enabled ? "msg91" : "local",
        enabled,
        widgetId,
        tokenAuth,
        otpLength,
        scriptUrls,
      };
      return cachedConfig;
    })
    .finally(() => {
      configPromise = null;
    });

  return configPromise;
}

/**
 * Load MSG91 `otp-provider.js` using sequential fallback URLs:
 *   1. https://verify.msg91.com/otp-provider.js
 *   2. https://verify.phone91.com/otp-provider.js
 */
function loadOtpProviderScript(urls = DEFAULT_SCRIPT_URLS) {
  if (typeof window === "undefined") {
    return Promise.reject(new Error("Window is not available."));
  }
  if (typeof window.initSendOTP === "function") {
    return Promise.resolve();
  }
  if (scriptLoadPromise) return scriptLoadPromise;

  scriptLoadPromise = new Promise((resolve, reject) => {
    let i = 0;
    function attempt() {
      const s = document.createElement("script");
      s.src = urls[i];
      s.async = true;
      s.onload = () => {
        if (typeof window.initSendOTP === "function") {
          resolve();
        } else {
          i += 1;
          if (i < urls.length) attempt();
          else {
            scriptLoadPromise = null;
            reject(
              new Error("MSG91 initSendOTP was not found after loading script."),
            );
          }
        }
      };
      s.onerror = () => {
        i += 1;
        if (i < urls.length) {
          attempt();
        } else {
          scriptLoadPromise = null;
          reject(new Error("Could not load MSG91 OTP provider script."));
        }
      };
      document.head.appendChild(s);
    }
    attempt();
  });

  return scriptLoadPromise;
}

/**
 * Wait until `window.sendOtp` / `window.verifyOtp` are exposed AND the widget's
 * async `getWidgetProcess` + invisible hCaptcha setup have completed.
 */
function waitForWidgetReady(instance, timeoutMs = 10000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    function check() {
      const methodsExposed =
        typeof window.sendOtp === "function" &&
        typeof window.verifyOtp === "function";
      const widgetData =
        typeof window.getWidgetData === "function"
          ? window.getWidgetData()
          : null;
      const captchaReady =
        !widgetData?.captchaValidations ||
        Boolean(instance?.captchaManager?.isInitialized);

      if (methodsExposed && widgetData && captchaReady) {
        resolve(widgetData);
        return;
      }
      if (Date.now() - start >= timeoutMs) {
        if (methodsExposed) {
          resolve(widgetData);
          return;
        }
        reject(new Error("MSG91 OTP widget did not initialize in time."));
        return;
      }
      window.setTimeout(check, 80);
    }
    check();
  });
}

/** Return the configured OTP digit count from live MSG91 widget metadata. */
export function getMsg91OtpLength() {
  if (typeof window !== "undefined" && typeof window.getWidgetData === "function") {
    const len = Number(window.getWidgetData()?.otpLength);
    if (len >= 4 && len <= 8) return len;
  }
  return Number(cachedConfig?.otpLength) || 4;
}

/**
 * Initialize MSG91 OTP Widget with `exposeMethods: true`.
 * Do NOT set `captchaRenderId` so `isHeadless()` stays true inside `otp-provider.js`
 * (allowing invisible hCaptcha execution and clean `sendOtp` payloads).
 */
export async function ensureMsg91Initialized() {
  const cfg = await fetchOtpWidgetConfig();
  if (!cfg.widgetId || isPlaceholderToken(cfg.tokenAuth)) {
    throw new Error("MSG91 widget tokenAuth is not configured yet.");
  }

  await loadOtpProviderScript(cfg.scriptUrls);

  const signature = `${cfg.widgetId}:${cfg.tokenAuth}`;
  if (
    initializedSignature !== signature ||
    typeof window.sendOtp !== "function" ||
    typeof window.verifyOtp !== "function"
  ) {
    const configuration = {
      widgetId: cfg.widgetId,
      tokenAuth: cfg.tokenAuth,
      exposeMethods: true,
      success: () => {},
      failure: () => {},
    };
    widgetInstance = window.initSendOTP(configuration);
    initializedSignature = signature;
  }

  const liveWidgetData = await waitForWidgetReady(widgetInstance);
  const liveOtpLength = Number(liveWidgetData?.otpLength);
  if (liveOtpLength >= 4 && liveOtpLength <= 8 && cachedConfig) {
    cachedConfig.otpLength = liveOtpLength;
  }
  return { ...cfg, otpLength: getMsg91OtpLength() };
}

function extractErrorMessage(err, fallback) {
  if (!err) return fallback;
  if (typeof err === "string") return err;
  return (
    err?.message ||
    err?.msg ||
    err?.error?.message ||
    (typeof err?.error === "string" ? err.error : "") ||
    err?.description ||
    fallback
  );
}

function extractReqId(data) {
  if (!data) return null;
  if (typeof data === "string") return data;
  return (
    data.message ||
    data.reqId ||
    data.request_id ||
    data?.data?.request_id ||
    data?.data?.reqId ||
    null
  );
}

function extractAccessToken(data) {
  if (!data) return null;
  if (typeof data === "string") return data;
  return (
    data["access-token"] ||
    data.access_token ||
    data.token ||
    data.message ||
    data?.data?.token ||
    data?.data?.message ||
    null
  );
}

/** Send OTP to mobile (`91XXXXXXXXXX`, no `+`) or email via MSG91 widget. */
export async function msg91SendOtp(identifier) {
  await ensureMsg91Initialized();
  const rawId = String(identifier || "").trim();
  const cleanIdentifier = rawId.includes("@") ? rawId : rawId.replace(/^\+/, "");
  return new Promise((resolve, reject) => {
    window.sendOtp(
      cleanIdentifier,
      (data) =>
        resolve({
          reqId: extractReqId(data),
          autoAccessToken:
            data?.invisibleVerified && data?.["access-token"]
              ? data["access-token"]
              : null,
          otpLength: getMsg91OtpLength(),
          raw: data,
        }),
      (err) =>
        reject(new Error(extractErrorMessage(err, "Could not send OTP via MSG91."))),
    );
  });
}

/**
 * Resend OTP via MSG91 widget.
 * Custom MSG91 widgets (`widgetType.value === "2"`) require explicit channel IDs:
 * `"11"` for SMS and `"3"` for Email.
 */
export async function msg91RetryOtp(reqId, identifier = "", channel = null) {
  if (typeof window === "undefined" || typeof window.retryOtp !== "function") {
    throw new Error("MSG91 widget is not initialized.");
  }
  let resolvedChannel = channel;
  if (resolvedChannel == null) {
    const widgetData =
      typeof window.getWidgetData === "function" ? window.getWidgetData() : null;
    if (String(widgetData?.widgetType?.value) === "2") {
      resolvedChannel = String(identifier || "").includes("@") ? "3" : "11";
    }
  }
  return new Promise((resolve, reject) => {
    window.retryOtp(
      resolvedChannel,
      (data) => resolve({ reqId: extractReqId(data) || reqId, raw: data }),
      (err) =>
        reject(new Error(extractErrorMessage(err, "Could not resend OTP via MSG91."))),
      reqId || undefined,
    );
  });
}

/** Verify typed OTP via MSG91 widget and return the signed `accessToken`. */
export async function msg91VerifyOtp(otp, reqId) {
  if (typeof window === "undefined" || typeof window.verifyOtp !== "function") {
    throw new Error("MSG91 widget is not initialized.");
  }
  return new Promise((resolve, reject) => {
    window.verifyOtp(
      String(otp || "").trim(),
      (data) => {
        const accessToken = extractAccessToken(data);
        if (!accessToken) {
          reject(new Error("MSG91 did not return a verification token."));
          return;
        }
        resolve({ accessToken, raw: data });
      },
      (err) =>
        reject(new Error(extractErrorMessage(err, "Invalid or expired OTP code."))),
      reqId || undefined,
    );
  });
}
