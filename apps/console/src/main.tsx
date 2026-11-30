/**
 * Entry point: load the runtime configuration, then render. A broken
 * configuration renders a static error page instead of a half-working console.
 */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./styles/app.css";
import { App } from "./App";
import { loadRuntimeConfig } from "./config";
import { ConfigErrorScreen } from "./features/auth/Screens";
import { I18nProvider } from "./i18n";
import { mountPoint } from "./lib/frame";

/**
 * The shell's service worker (contract C2) keeps the static console
 * available without a connection; see `public/sw.js` for what it caches and
 * what never. Production builds only: the dev server serves modules that
 * change with every edit.
 */
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined);
}

// The console is the content of the kit frame's main region (ADR-0084).
const root = createRoot(mountPoint());

loadRuntimeConfig()
  .then((config) => {
    root.render(
      <StrictMode>
        <App config={config} />
      </StrictMode>,
    );
  })
  .catch(() => {
    root.render(
      <StrictMode>
        <I18nProvider defaultLocale="de">
          <ConfigErrorScreen />
        </I18nProvider>
      </StrictMode>,
    );
  });
