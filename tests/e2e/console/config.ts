/**
 * Constants of the console smoke server (`console/server.ts`). Only erasable
 * TypeScript syntax: the server runs directly under Node's type stripping.
 */
const raw = process.env["PAPAIA_STUDIO_E2E_CONSOLE_PORT"];
const port = raw === undefined ? 4750 : Number(raw);
if (!Number.isInteger(port) || port <= 0 || port > 65535) {
  throw new Error(`PAPAIA_STUDIO_E2E_CONSOLE_PORT must be a TCP port, got ${String(raw)}`);
}

export const CONSOLE_PORT = port;
export const CONSOLE_ORIGIN = `http://localhost:${String(port)}`;
