import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import ErrorBoundary from "./components/common/ErrorBoundary";
import "./styles/index.css";
import "./styles/storefront-refresh.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary app="customer">
      <App />
    </ErrorBoundary>
  </React.StrictMode>,
);

// PWA: register the service worker (public/sw.js). Failures are silent —
// the store works fully without it, it only adds installability + offline
// shell caching.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
