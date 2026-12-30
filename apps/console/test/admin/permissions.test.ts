/**
 * The console hides what a role cannot do; the server refuses it. These
 * tests keep the two in step by reading the server's own definitions, so a
 * renamed or added role fails here instead of silently hiding a page (or
 * showing one that only answers 403).
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { CAPABILITIES, can, PLATFORM_ROLES } from "../../src/features/admin/permissions";

const ROOT = resolve(__dirname, "../../../..");

function read(path: string): string {
  return readFileSync(resolve(ROOT, path), "utf8");
}

/** `Role.PLATFORM_ADMIN` -> `platform_admin`; `*COMPLIANCE_READERS` expands to its members. */
function serverTuple(source: string, name: string): string[] {
  const line = new RegExp(`^${name} = \\(([^)]*)\\)`, "mu").exec(source)?.[1];
  if (line === undefined) throw new Error(`${name} not found`);
  const compliance = /COMPLIANCE_READERS = frozenset\(\{([^}]*)\}\)/u.exec(read("services/control-plane/src/papaia_studio_control_plane/roles.py"))?.[1] ?? "";
  const expanded = line.replace("*COMPLIANCE_READERS", compliance);
  return [...expanded.matchAll(/Role\.([A-Z_]+)/gu)].map((m) => (m[1] ?? "").toLowerCase()).sort();
}

describe("platform roles", () => {
  it("match the roles defined in the core package", () => {
    const core = read("packages/core/src/papaia_studio_core/roles.py");
    const block = /frozenset\(\s*\{([^}]*)\}/su.exec(core)?.[1] ?? "";
    const names = [...block.matchAll(/"([a-z_]+)"/gu)].map((m) => m[1]).sort();
    expect(names.length).toBeGreaterThan(10);
    expect(Object.values(PLATFORM_ROLES).sort()).toEqual(names);
  });

  it("mirror the control-plane guards of the administration API", () => {
    const admin = read("services/control-plane/src/papaia_studio_control_plane/api/admin.py");
    expect([...CAPABILITIES.adminRead].sort()).toEqual(serverTuple(admin, "_READERS"));
    expect([...CAPABILITIES.simulateAccess].sort()).toEqual(serverTuple(admin, "_SIMULATORS"));
  });

  it("open an app record to the platform administration and the registry readers", () => {
    const apps = read("services/control-plane/src/papaia_studio_control_plane/api/apps.py");
    const inventory = read("services/control-plane/src/papaia_studio_control_plane/api/inventory.py");
    expect([...CAPABILITIES.appRecordRead].sort()).toEqual(serverTuple(apps, "_REGISTRY_READERS"));
    expect([...CAPABILITIES.inventoryRead].sort()).toEqual(serverTuple(inventory, "_INVENTORY_READERS"));
    // Whoever opens an app record also sees the inventory it comes from.
    expect(CAPABILITIES.appRecordRead.every((r) => (CAPABILITIES.inventoryRead as readonly string[]).includes(r))).toBe(true);
    expect(can([PLATFORM_ROLES.platformAdmin], "appRecordRead")).toBe(true);
  });
});

describe("can", () => {
  it("grants a capability to any of its roles and nothing else", () => {
    expect(can([PLATFORM_ROLES.killswitch], "killWrite")).toBe(true);
    expect(can([PLATFORM_ROLES.platformAdmin], "killWrite")).toBe(false);
    expect(can([PLATFORM_ROLES.helpdesk], "simulateAccess")).toBe(true);
    expect(can([PLATFORM_ROLES.helpdesk], "platformWrite")).toBe(false);
    expect(can([], "adminRead")).toBe(false);
  });

  it("keeps qualification writes and tool-change approval away from platform administrators", () => {
    // Separation of duties: the person who runs the platform does not certify people or data.
    expect(can([PLATFORM_ROLES.platformAdmin], "qualificationWrite")).toBe(false);
    expect(can([PLATFORM_ROLES.platformAdmin], "toolChangeApprove")).toBe(false);
  });
});
