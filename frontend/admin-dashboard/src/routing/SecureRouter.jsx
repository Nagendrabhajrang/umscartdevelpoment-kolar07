import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  BrowserRouter,
  Router,
  UNSAFE_createMemoryHistory as createMemoryHistory,
  createPath,
} from "react-router-dom";
import {
  currentLogicalUrl,
  decodeSecureUrl,
  issueSecureUrl,
  pageTokenFromPath,
  secureHomeUrl,
  secureUrlConfig,
} from "./secureUrlClient";


const EXTERNAL_PROTOCOLS = new Set(["http:", "https:", "mailto:", "tel:"]);

function isExternal(to) {
  if (typeof to !== "string" || !/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(to)) {
    return false;
  }
  try {
    const parsed = new URL(to, window.location.origin);
    if (!EXTERNAL_PROTOCOLS.has(parsed.protocol)) return false;
    // Same-origin absolute HTTP(S) URLs are internal routes. Mail and phone
    // links always leave the SPA; other schemes are never navigated to.
    return (
      parsed.protocol === "mailto:" ||
      parsed.protocol === "tel:" ||
      parsed.origin !== window.location.origin
    );
  } catch {
    return false;
  }
}

function logicalFrom(to) {
  if (typeof to === "string" && /^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(to)) {
    try {
      const parsed = new URL(to, window.location.origin);
      if (
        (parsed.protocol === "http:" || parsed.protocol === "https:") &&
        parsed.origin === window.location.origin
      ) {
        return `${parsed.pathname}${parsed.search}${parsed.hash}`;
      }
      if (EXTERNAL_PROTOCOLS.has(parsed.protocol)) return to;
    } catch {
      // Malformed and unsafe destinations must not reach browser navigation.
    }
    return "#";
  }
  return typeof to === "string" ? to : createPath(to);
}

function Loading() {
  return <div role="status" aria-live="polite">Loading…</div>;
}

function SecureMemoryRouter({
  history: memory,
  app,
  basename,
  pagePrefix,
  initialSecureUrl,
  children,
}) {
  const [state, setState] = useState({
    action: memory.action,
    location: memory.location,
  });
  const [, setVersion] = useState(0);
  const cacheRef = useRef(new Map());
  const navigationRef = useRef(0);
  const mountedRef = useRef(true);
  const secureHistoryRef = useRef(null);

  const getSecureUrl = useCallback(
    (logical) => {
      const cached = cacheRef.current.get(logical);
      if (typeof cached === "string") return Promise.resolve(cached);
      if (cached) return cached;
      const pending = issueSecureUrl(logical, app, "page")
        .then((url) => {
          cacheRef.current.set(logical, url);
          return url;
        })
        .catch((error) => {
          cacheRef.current.delete(logical);
          throw error;
        });
      cacheRef.current.set(logical, pending);
      return pending;
    },
    [app],
  );

  const prefetch = useCallback(
    (logical) => {
      if (isExternal(logical) || cacheRef.current.has(logical)) return;
      getSecureUrl(logical)
        .then(() => {
          if (mountedRef.current) setVersion((version) => version + 1);
        })
        .catch(() => {});
    },
    [getSecureUrl],
  );

  const syncBrowserUrl = useCallback(
    (logical, replace) => {
      const sequence = ++navigationRef.current;
      getSecureUrl(logical)
        .then((url) => {
          if (!mountedRef.current || sequence !== navigationRef.current) return;
          const method = replace ? "replaceState" : "pushState";
          window.history[method]({}, "", url);
        })
        .catch(() => {
          // Fail closed: never put the decrypted path back into the address bar.
        });
    },
    [getSecureUrl],
  );

  useLayoutEffect(() => memory.listen(setState), [memory]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      navigationRef.current += 1;
    };
  }, []);

  useEffect(() => {
    const onPopState = async () => {
      const sequence = ++navigationRef.current;
      const token = pageTokenFromPath(window.location.pathname, pagePrefix);
      try {
        if (token) {
          const decoded = await decodeSecureUrl(token, "page");
          if (decoded.app !== app || sequence !== navigationRef.current) return;
          memory.replace(decoded.path);
          return;
        }
        const logical = currentLogicalUrl();
        const url = await getSecureUrl(logical);
        if (sequence !== navigationRef.current) return;
        window.history.replaceState({}, "", url);
        memory.replace(logical);
      } catch {
        // Keep the current opaque URL if a history entry cannot be decoded.
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [app, getSecureUrl, memory, pagePrefix]);

  if (!secureHistoryRef.current) {
    secureHistoryRef.current = {
      ...memory,
      createHref: (to) => {
        if (isExternal(to)) return logicalFrom(to);
        const logical = logicalFrom(to);
        const cached = cacheRef.current.get(logical);
        if (typeof cached === "string") return cached;
        prefetch(logical);
        // The href becomes the opaque URL as soon as the token is issued.
        // Click navigation is handled by the wrapped navigator below.
        return "#";
      },
      createURL: (to) => new URL(logicalFrom(to), window.location.origin),
      encodeLocation: (to) => memory.encodeLocation(to),
      push: (to, navigationState) => {
        if (isExternal(to)) {
          window.location.assign(logicalFrom(to));
          return;
        }
        const logical = logicalFrom(to);
        memory.push(logical, navigationState);
        syncBrowserUrl(logical, false);
      },
      replace: (to, navigationState) => {
        if (isExternal(to)) {
          window.location.replace(logicalFrom(to));
          return;
        }
        const logical = logicalFrom(to);
        memory.replace(logical, navigationState);
        syncBrowserUrl(logical, true);
      },
      go: (delta) => window.history.go(delta),
    };
  }

  const initialLogical = logicalFrom(memory.location);
  if (initialSecureUrl && !cacheRef.current.has(initialLogical)) {
    cacheRef.current.set(initialLogical, initialSecureUrl);
  }

  return (
    <Router
      basename={basename}
      location={state.location}
      navigationType={state.action}
      navigator={secureHistoryRef.current}
    >
      {children}
    </Router>
  );
}

/**
 * Chooses the normal browser router when the backend feature is off, or a
 * memory-backed router whose browser history always contains opaque URLs.
 */
export default function SecureRouter({ app, basename = "/", children }) {
  const [state, setState] = useState({ mode: "loading" });

  useEffect(() => {
    let active = true;
    async function start() {
      const config = await secureUrlConfig();
      if (!active) return;
      if (!config.available && !config.legacy) {
        setState({ mode: "error" });
        return;
      }
      if (!config.enabled) {
        setState({ mode: "legacy" });
        return;
      }

      const token = pageTokenFromPath(window.location.pathname, config.pagePrefix);
      if (token) {
        try {
          const decoded = await decodeSecureUrl(token, "page");
          if (decoded.app !== app) throw new Error("Wrong application token");
          if (!active) return;
          setState({
            mode: "secure",
            history: createMemoryHistory({
              initialEntries: [decoded.path],
              v5Compat: true,
            }),
            pagePrefix: config.pagePrefix,
            initialSecureUrl: window.location.pathname,
          });
        } catch {
          if (active) setState({ mode: "error" });
        }
        return;
      }

      const logical = currentLogicalUrl();
      try {
        const secureUrl = await issueSecureUrl(logical, app, "page");
        if (!active) return;
        window.history.replaceState({}, "", secureUrl);
        setState({
          mode: "secure",
          history: createMemoryHistory({ initialEntries: [logical], v5Compat: true }),
          pagePrefix: config.pagePrefix,
          initialSecureUrl: secureUrl,
        });
      } catch {
        if (active) setState({ mode: "error" });
      }
    }
    start();
    return () => {
      active = false;
    };
  }, [app]);

  if (state.mode === "legacy") {
    return <BrowserRouter basename={basename}>{children}</BrowserRouter>;
  }
  if (state.mode === "secure") {
    return (
      <SecureMemoryRouter
        history={state.history}
        app={app}
        basename={basename}
        pagePrefix={state.pagePrefix}
        initialSecureUrl={state.initialSecureUrl}
      >
        {children}
      </SecureMemoryRouter>
    );
  }
  if (state.mode === "error") {
    return (
      <div role="alert">
        The secure page could not be opened.{" "}
        <button
          type="button"
          onClick={() => {
            secureHomeUrl(app, basename)
              .then((url) => window.location.assign(url))
              .catch(() => window.location.reload());
          }}
        >
          Try again
        </button>
      </div>
    );
  }
  return <Loading />;
}
