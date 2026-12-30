/**
 * Constants of the phone suite (`phone/server.ts`). Only erasable TypeScript
 * syntax: the server runs directly under Node's type stripping.
 */
function port(name: string, fallback: number): number {
  const raw = process.env[name];
  const value = raw === undefined ? fallback : Number(raw);
  if (!Number.isInteger(value) || value <= 0 || value > 65535) throw new Error(`${name} must be a TCP port, got ${String(raw)}`);
  return value;
}

export const PHONE_PORT = port("PAPAIA_STUDIO_E2E_PHONE_PORT", 4760);
export const PHONE_APP_PORT = port("PAPAIA_STUDIO_E2E_PHONE_APP_PORT", 4761);
export const PHONE_ORIGIN = `http://localhost:${String(PHONE_PORT)}`;
/** Another site than the shell, as in production. */
export const PHONE_APP_ORIGIN = `http://127.0.0.1:${String(PHONE_APP_PORT)}`;

/** Session cookie of the suite: `de` or `en` signs in a person with that language, anything else nobody. */
export const SESSION = "phone_session";

/** The three apps of the suite. `HIDDEN` exists, but the person may not open it. */
export const ORDERS = { id: "8d6f1c2e-0000-4000-8000-00000000000a", slug: "orders" } as const;
export const STOCK = { id: "8d6f1c2e-0000-4000-8000-00000000000b", slug: "orders-stock" } as const;
export const HIDDEN = { id: "8d6f1c2e-0000-4000-8000-00000000000c", slug: "secret-plan" } as const;
/** The builder's starter "driver orders" as it is, with hand-over and assignments (ADR-0104). */
export const DRIVERS = { id: "8d6f1c2e-0000-4000-8000-00000000000d", slug: "driver-orders" } as const;
