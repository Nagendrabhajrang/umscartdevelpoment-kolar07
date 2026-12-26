const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

// Each frontend has its own copy of this module so API tokens are issued with
// the correct application identity. The admin copy uses "admin".
export const SECURE_APP = "customer";

function apiOrigin() {
  if (typeof window === "undefined") return "";
  try {
    return new URL(API_BASE, window.location.origin).origin;
  } catch {
    return window.location.origin;
  }
}

export const SECURE_URL_CONTROL = `${apiOrigin()}/api/v1/secure-url`;
export const DEFAULT_PAGE_PREFIX = "/_pages/";

let configPromise;

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    credentials: "include",
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    const error = new Error(`Secure URL request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

/** The backend is the source of truth for whether encrypted URLs are active. */
export function secureUrlConfig() {
  if (!configPromise) {
    configPromise = requestJson(`${SECURE_URL_CONTROL}/`)
      .then((data) => ({
        available: true,
        enabled: Boolean(data?.enabled),
        pagePrefix: data?.page_prefix || DEFAULT_PAGE_PREFIX,
      }))
      .catch((error) => ({
        available: false,
        // An older backend may not have the control endpoint at all. That is
        // explicitly a legacy installation, not an unknown secure outage.
        legacy: error?.status === 404,
        enabled: false,
        pagePrefix: DEFAULT_PAGE_PREFIX,
      }));
  }
  return configPromise;
}

export async function encryptedUrlsEnabled() {
  const config = await secureUrlConfig();
  if (!config.available && !config.legacy) {
    throw new Error("Secure URL configuration is unavailable.");
  }
  return config.enabled;
}

/** Return a legacy home URL only when the backend explicitly says it is off. */
export async function secureHomeUrl(app = SECURE_APP, basename = "/") {
  const config = await secureUrlConfig();
  if (!config.available && !config.legacy) {
    throw new Error("Secure URL configuration is unavailable.");
  }
  const normalizedBase = basename && basename !== "/" ? basename : "/";
  const logical = normalizedBase.endsWith("/")
    ? normalizedBase
    : `${normalizedBase}/`;
  if (!config.enabled) return logical;
  return issueSecureUrl(logical, app, "page");
}

export function pageTokenFromPath(pathname, prefix = DEFAULT_PAGE_PREFIX) {
  if (!pathname?.startsWith(prefix)) return null;
  const rest = pathname.slice(prefix.length);
  const match = rest.match(/^([A-Za-z0-9_-]+)\/?$/);
  return match ? match[1] : null;
}

export function currentLogicalUrl() {
  return `${window.location.pathname}${window.location.search}${window.location.hash}`;
}

export async function issueSecureUrl(logicalUrl, app, kind = "page") {
  const data = await requestJson(`${SECURE_URL_CONTROL}/`, {
    method: "POST",
    body: JSON.stringify({ path: logicalUrl, kind, app }),
  });
  if (!data?.url) throw new Error("The server did not return an encrypted URL.");
  if (kind === "page") {
    const config = await secureUrlConfig();
    const target = new URL(data.url, window.location.origin);
    if (
      target.origin !== window.location.origin ||
      target.username ||
      target.password ||
      target.search ||
      target.hash ||
      !pageTokenFromPath(target.pathname, config.pagePrefix || DEFAULT_PAGE_PREFIX)
    ) {
      throw new Error("The secure URL service returned an invalid page URL.");
    }
  }
  return data.url;
}

export async function decodeSecureUrl(token, kind = "page") {
  return requestJson(`${SECURE_URL_CONTROL}/decode/`, {
    method: "POST",
    body: JSON.stringify({ token, kind }),
  });
}

const apiTokenCache = new Map();

function isControlPath(pathname) {
  const normalized = pathname.replace(/\/+$/, "") || "/";
  return (
    normalized === "/api/v1/secure-url" ||
    normalized === "/api/v1/secure-url/decode"
  );
}

function isApiPath(pathname) {
  return pathname === "/api" || pathname.startsWith("/api/");
}

/**
 * Return an opaque, same-origin API URL, or null when legacy transport should
 * be used. The complete path and query are encrypted; fragments are not sent
 * to an API gateway because browsers never include them in HTTP requests.
 */
export async function encryptedApiUrl(logicalUrl, app = SECURE_APP) {
  const config = await secureUrlConfig();
  if (!config.available && !config.legacy) {
    throw new Error("Secure URL configuration is unavailable.");
  }
  if (!config.enabled) return null;
  const baseOrigin = apiOrigin() || window.location.origin;
  let parsed;
  try {
    parsed = new URL(logicalUrl, baseOrigin);
  } catch {
    throw new Error("The API URL is invalid.");
  }
  const allowedOrigins = new Set([baseOrigin, window.location.origin]);
  if (!isApiPath(parsed.pathname) || isControlPath(parsed.pathname)) {
    return null;
  }
  if (!allowedOrigins.has(parsed.origin)) {
    throw new Error("Refusing to send an API request to another origin.");
  }
  const logical = `${parsed.pathname}${parsed.search}`;
  const cacheKey = `${app}|${parsed.origin}${logical}`;
  if (apiTokenCache.has(cacheKey)) return apiTokenCache.get(cacheKey);
  const pending = issueSecureUrl(logical, app, "api")
    .then((url) => {
      const target = new URL(url, parsed.origin);
      // Never forward credentials to an unexpected origin if a proxy or
      // compromised control endpoint returns a malformed URL.
      if (target.origin !== parsed.origin) {
        throw new Error("The secure URL service returned another origin.");
      }
      apiTokenCache.set(cacheKey, target.toString());
      return target.toString();
    })
    .catch((error) => {
      apiTokenCache.delete(cacheKey);
      throw error;
    });
  apiTokenCache.set(cacheKey, pending);
  return pending;
}

/**
 * Fetch wrapper for auth/OTP requests that use fetch directly instead of the
 * shared Axios instance. Control-plane requests stay on their fixed endpoint
 * so token issuance itself cannot recurse. Request objects retain their method,
 * headers, body and credentials when their URL is replaced.
 */
export async function secureFetch(input, init = {}) {
  const isRequest =
    typeof Request !== "undefined" && input instanceof Request;
  const isUrl = typeof input === "string" || input instanceof URL;
  if (!isRequest && !isUrl) return fetch(input, init);

  const original = isRequest ? input.url : input.toString();
  const parsed = new URL(original, window.location.origin);
  const secure = await encryptedApiUrl(parsed.href);
  if (!secure) return fetch(input, init);

  const target = new URL(secure, parsed.origin);
  if (isRequest) {
    return fetch(new Request(target.toString(), input), init);
  }
  return fetch(target.toString(), init);
}
