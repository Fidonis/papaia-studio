/**
 * Composition root: providers and the router over the route table (`routes.tsx`).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { createBrowserRouter, RouterProvider } from "react-router";

import { ApiProvider, SessionGate } from "./api/context";
import { shouldRetry } from "./api/queries";
import { ToastProvider } from "./components/Toasts";
import type { RuntimeConfig } from "./config";
import { GatewayFailureScreen, LoadingScreen, SignInScreen } from "./features/auth/Screens";
import { kioskPublicView } from "./features/kiosk/KioskPages";
import { OfflineProvider } from "./features/offline/OfflineProvider";
import { I18nProvider } from "./i18n";
import { CommandProvider } from "./lib/commands";
import { ThemeProvider } from "./lib/theme";
import { routes } from "./routes";

export { isAvailable, routes } from "./routes";

/** Query defaults: client errors (4xx) are final; only network and 5xx errors are retried. */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        retry: shouldRetry,
      },
      mutations: { retry: false },
    },
  });
}

/** Providers below the router-independent layer. Used by the app and by tests. */
export function Providers({ config, queryClient, fetch, children }: {
  readonly config: RuntimeConfig;
  readonly queryClient: QueryClient;
  readonly fetch?: typeof globalThis.fetch;
  readonly children: ReactNode;
}): ReactNode {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <I18nProvider defaultLocale={config.defaultLocale}>
          <ApiProvider config={config} {...(fetch === undefined ? {} : { fetch })}>
            <ToastProvider>
              <CommandProvider>
                <SessionGate
                  loading={<LoadingScreen />}
                  signIn={(href, reason) => <SignInScreen href={href} reason={reason} />}
                  failure={(retry) => <GatewayFailureScreen onRetry={retry} />}
                  publicView={(href) => kioskPublicView((window.location as Partial<Location>).pathname, href)}
                >
                  <OfflineProvider>{children}</OfflineProvider>
                </SessionGate>
              </CommandProvider>
            </ToastProvider>
          </ApiProvider>
        </I18nProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

const router = createBrowserRouter(routes);
const queryClient = createQueryClient();

export function App({ config }: { readonly config: RuntimeConfig }): ReactNode {
  return (
    <Providers config={config} queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>
  );
}
