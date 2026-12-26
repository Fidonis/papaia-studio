/**
 * API and session context.
 *
 * The session lives in the gateway (BFF, spec §4). The console only learns
 * who is signed in (`GET /gw/v1/session`) and the CSRF token. A 401 on any
 * call switches the console to the sign-in screen; signing in is a top-level
 * navigation to `/gw/v1/auth/login`, because the OIDC redirect dance must happen
 * in the browser window, not in a fetch.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";

import type { RuntimeConfig } from "../config";
import { isInUse, useWatchUse } from "../lib/inUse";
import { type Api, createApi } from "./endpoints";
import { ApiClient, ApiError, readCookie } from "./http";
import { clearSessionData } from "./queries";
import type { Session } from "./types";

interface ApiContextValue {
  readonly api: Api;
  readonly config: RuntimeConfig;
  /** Current CSRF token (cookie first, session answer as fallback). */
  readonly csrfToken: () => string;
  readonly expired: boolean;
  /** Injected fetch (tests); undefined means the global one. */
  readonly fetch: typeof fetch | undefined;
  readonly markExpired: () => void;
  readonly setSessionToken: (token: string) => void;
}

const ApiContext = createContext<ApiContextValue | undefined>(undefined);

export interface ApiProviderProps {
  readonly config: RuntimeConfig;
  /** Injected in tests; defaults to the global fetch. */
  readonly fetch?: typeof fetch;
  readonly children: ReactNode;
}

/**
 * Holds the CSRF token from the session answer. A plain object instead of a
 * React ref because the API clients read it lazily, outside rendering.
 */
class TokenHolder {
  private value = "";

  get(): string {
    return this.value;
  }

  set(token: string): void {
    this.value = token;
  }
}

/** Creates the API clients for the lifetime of the page. */
export function ApiProvider({ config, fetch: doFetch, children }: ApiProviderProps): ReactNode {
  const [sessionToken] = useState(() => new TokenHolder());
  const [expired, setExpired] = useState(false);
  const queryClient = useQueryClient();
  useWatchUse();

  const value = useMemo<ApiContextValue>(() => {
    const csrfToken = (): string => readCookie(config.csrfCookie) ?? sessionToken.get();
    const markExpired = (): void => {
      // Cached answers belong to the person whose session ended; drop them
      // before anyone else can sign in on this device.
      clearSessionData(queryClient);
      setExpired(true);
    };
    const common = {
      csrfToken,
      onUnauthorized: markExpired,
      inUse: isInUse,
      ...(doFetch === undefined ? {} : { fetch: doFetch }),
    };
    const api = new ApiClient({ ...common, baseUrl: config.apiBase });
    const gateway = new ApiClient({ ...common, baseUrl: config.gatewayBase });
    return {
      api: createApi(api, gateway),
      config,
      fetch: doFetch,
      csrfToken,
      expired,
      markExpired,
      setSessionToken: (token: string) => {
        sessionToken.set(token);
      },
    };
  }, [config, doFetch, expired, sessionToken, queryClient]);

  return <ApiContext.Provider value={value}>{children}</ApiContext.Provider>;
}

function useApiContext(): ApiContextValue {
  const value = useContext(ApiContext);
  if (value === undefined) {
    throw new Error("useApi must be used inside <ApiProvider>");
  }
  return value;
}

/** The typed endpoint set. */
export function useApi(): Api {
  return useApiContext().api;
}

/** Validated runtime configuration. */
export function useConfig(): RuntimeConfig {
  return useApiContext().config;
}

/** Switches the console to the sign-in screen (e.g. when an RPC reports `session_expired`). */
export function useMarkExpired(): () => void {
  return useApiContext().markExpired;
}

/** The fetch implementation API calls use (for the SDK fetch transport). */
export function useFetchImpl(): typeof fetch | undefined {
  return useApiContext().fetch;
}

/** Current CSRF token getter (for the SDK fetch transport). */
export function useCsrfToken(): () => string {
  return useApiContext().csrfToken;
}

const SessionContext = createContext<Session | undefined>(undefined);

/** The signed-in user. Only available below {@link SessionGate}. */
export function useSession(): Session {
  const value = useContext(SessionContext);
  if (value === undefined) {
    throw new Error("useSession must be used inside <SessionGate>");
  }
  return value;
}

/** True when the user holds `role`. UI hint only; the server enforces roles. */
export function useHasRole(role: string): boolean {
  return useSession().user.roles.includes(role);
}

/** Builds the gateway login URL. `returnTo` must be a same-origin path. */
export function loginUrl(gatewayBase: string, returnTo: string): string {
  const safe = returnTo.startsWith("/") && !returnTo.startsWith("//") ? returnTo : "/";
  return `${gatewayBase}/v1/auth/login?return_to=${encodeURIComponent(safe)}`;
}

export interface SessionGateProps {
  /** Rendered while the session is unknown. */
  readonly loading: ReactNode;
  /** Rendered when nobody is signed in or the session expired. */
  readonly signIn: (loginHref: string, reason: "signed_out" | "expired") => ReactNode;
  /** Rendered when the gateway cannot be reached. */
  readonly failure: (retry: () => void) => ReactNode;
  /**
   * View for paths that work without a session (the kiosk start and
   * enrolment pages, contract §5 S9); `null` falls back to `signIn`.
   */
  readonly publicView?: (loginHref: string) => ReactNode;
  readonly children: ReactNode;
}

/** Loads the session and renders children only for a signed-in user. */
export function SessionGate({ loading, signIn, failure, publicView, children }: SessionGateProps): ReactNode {
  const { api, config, expired, setSessionToken } = useApiContext();
  const query = useQuery({
    queryKey: ["session"],
    queryFn: () => api.session(),
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 2,
    staleTime: 5 * 60_000,
  });

  useEffect(() => {
    if (query.data !== undefined) {
      if (query.data.csrf_token !== undefined) {
        setSessionToken(query.data.csrf_token);
      }
    }
  }, [query.data, setSessionToken]);

  const here = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  const href = loginUrl(config.gatewayBase, here);

  const open = publicView?.(href) ?? null;
  if (expired) {
    return open ?? signIn(href, "expired");
  }
  if (query.isPending) {
    return loading;
  }
  if (query.isError) {
    if (query.error instanceof ApiError && query.error.status === 401) {
      return open ?? signIn(href, "signed_out");
    }
    return failure(() => void query.refetch());
  }
  return <SessionContext.Provider value={query.data}>{children}</SessionContext.Provider>;
}
