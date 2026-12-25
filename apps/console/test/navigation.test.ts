import { describe, expect, it } from "vitest";

import { ROLES } from "../src/api/types";
import { isAvailable } from "../src/App";
import { PLATFORM_ROLES } from "../src/features/admin/permissions";
import { isItemActive, NAVIGATION, splitTarget, visibleNavigation } from "../src/layout/navigation";
import { leavesConsole, PEOPLE_PATH, peoplePath } from "../src/lib/documentLinks";
import { PEOPLE_META } from "../src/lib/frame";
import { inKitFrame } from "./utils";

const targets = (roles: readonly string[], level: number, available?: (p: string) => boolean): string[] =>
  visibleNavigation(roles, level, available).flatMap((s) => s.items.map((i) => i.to));

describe("the former page Personen (PLT-77, RE-78)", () => {
  it("has no route and no entry; links to it load the document", () => {
    expect(isAvailable(PEOPLE_PATH)).toBe(false);
    expect(isAvailable(`${PEOPLE_PATH}/u-erika`)).toBe(false);
    expect(NAVIGATION.flatMap((s) => s.items).filter((i) => leavesConsole(i.to))).toEqual([]);
    expect(leavesConsole("/admin/users?tab=people")).toBe(true);
    expect(leavesConsole("/admin/users-report")).toBe(false);
    expect(leavesConsole("/admin/access")).toBe(false);
  });

  it("is linked only while the platform has a manager", () => {
    const people = document.createElement("meta");
    people.name = PEOPLE_META;
    for (const [profile, manager, path] of [["standalone", false, undefined], ["papaia", false, undefined], ["papaia", true, PEOPLE_PATH]] as const) {
      const leave = inKitFrame({ lang: "de", theme: null, profile });
      if (manager) document.head.append(people);
      expect(peoplePath()).toBe(path);
      people.remove();
      leave();
    }
  });
});

describe("search and data paths (S-24 Nr. 3)", () => {
  it("has a search page and draws data paths with the route symbol", () => {
    expect(isAvailable("/search")).toBe(true);
    const items = NAVIGATION.flatMap((s) => s.items);
    expect(items[0]?.to).toBe("/search");
    expect(items.find((i) => i.id === "data-flows")?.icon).toBe("route");
  });
});

describe("visibleNavigation", () => {
  it("shows only the public areas to a Q0 user without roles", () => {
    expect(targets([], 0)).toEqual(["/search", "/catalog", "/qualification", "/about/manager-visibility", "/help/why"]);
  });

  it("adds building from Q1", () => {
    expect(targets([], 1)).toEqual(expect.arrayContaining(["/apps", "/build/new", "/build/developers"]));
    // One way in: no separate "new app", "drafts" or command line items.
    expect(targets([], 1)).not.toEqual(expect.arrayContaining(["/apps/new"]));
    expect(targets([], 1).filter((t) => t === "/drafts" || t === "/device")).toEqual([]);
  });

  it("unlocks areas by role", () => {
    expect(targets([ROLES.reviewer], 4)).toContain("/reviews");
    expect(targets([PLATFORM_ROLES.worksCouncilReader], 0)).toEqual(expect.arrayContaining(["/compliance/works-council", "/compliance/metrics"]));
    expect(targets([PLATFORM_ROLES.worksCouncil], 0)).toContain("/compliance/works-council");
    expect(targets([PLATFORM_ROLES.worksCouncil], 0)).not.toContain("/compliance/audit");
    expect(targets([PLATFORM_ROLES.killswitch], 0)).toContain("/admin/emergency-stop");
    expect(targets([PLATFORM_ROLES.killswitch], 0)).not.toContain("/admin/integrations/catalog");
    expect(targets([PLATFORM_ROLES.privacyCoordinator], 0)).toContain("/compliance/privacy");
    expect(targets([PLATFORM_ROLES.platformAdmin], 0)).toEqual(
      expect.arrayContaining(["/admin/overview", "/admin/integrations/catalog", "/admin/integrations", "/admin/integrations/catalog?tab=llm", "/admin/policies", "/admin/settings", "/admin/access"]),
    );
    // Helpdesk simulates access, but changes nothing; people are the manager's (PLT-77).
    expect(targets([PLATFORM_ROLES.helpdesk], 0)).toEqual(expect.arrayContaining(["/admin/access"]));
    expect(targets([PLATFORM_ROLES.helpdesk], 0)).not.toContain("/admin/settings");
  });

  it.each([
    PLATFORM_ROLES.teamReviewer,
    PLATFORM_ROLES.dataOwner,
    PLATFORM_ROLES.dpo,
    PLATFORM_ROLES.iso,
    PLATFORM_ROLES.worksCouncil,
    PLATFORM_ROLES.auditor,
    PLATFORM_ROLES.dpoReader,
    PLATFORM_ROLES.worksCouncilReader,
    ROLES.reviewer,
  ])("shows the review queue to %s at any level", (role) => {
    expect(targets([role], 0)).toContain("/reviews");
  });

  it("shows the review queue to Q4 team members without a role, but not below", () => {
    expect(targets([], 4)).toContain("/reviews");
    expect(targets([], 3)).not.toContain("/reviews");
    expect(targets([PLATFORM_ROLES.platformAdmin, PLATFORM_ROLES.killswitch, PLATFORM_ROLES.helpdesk], 3)).not.toContain("/reviews");
  });

  it("drops empty sections", () => {
    expect(visibleNavigation([], 0).map((s) => s.label)).toEqual(["nav.sections.apps", "nav.sections.learn"]);
  });

  it("hides items whose page this build does not contain", () => {
    const all = targets(Object.values(ROLES), 4);
    const available = targets(Object.values(ROLES), 4, isAvailable);
    expect(available.length).toBeLessThanOrEqual(all.length);
    for (const to of available) expect(isAvailable(splitTarget(to).path), to).toBe(true);
    expect(isAvailable("/catalog")).toBe(true);
    expect(isAvailable("/build/app-1")).toBe(true);
    expect(isAvailable("/does-not-exist")).toBe(false);
  });

  it("gives every item a unique id and every section at least one item", () => {
    const ids = NAVIGATION.flatMap((s) => s.items.map((i) => i.id));
    expect(new Set(ids).size).toBe(ids.length);
    for (const section of NAVIGATION) expect(section.items.length).toBeGreaterThan(0);
  });

  it("labels every item with its page title (or the tab it opens), never a separate nav text (UX-12)", () => {
    for (const item of NAVIGATION.flatMap((s) => s.items)) {
      const { params } = splitTarget(item.to);
      if (params.has("tab")) {
        expect(item.label, item.id).toMatch(/\.tabs\./u);
      } else {
        expect(item.label, item.id).toMatch(/\.(title|draftsTitle)$/u);
      }
    }
  });
});

describe("isItemActive", () => {
  const items = NAVIGATION.flatMap((s) => s.items);
  const item = (id: string): (typeof items)[number] => {
    const found = items.find((i) => i.id === id);
    if (found === undefined) throw new Error(id);
    return found;
  };

  it("matches admin tabs by query", () => {
    const search = new URLSearchParams("tab=views");
    expect(isItemActive(item("views"), "/admin/integrations/catalog", search, items)).toBe(true);
    expect(isItemActive(item("llm"), "/admin/integrations/catalog", search, items)).toBe(false);
  });

  it("prefers the most specific path", () => {
    const none = new URLSearchParams();
    expect(isItemActive(item("developers"), "/build/developers", none, items)).toBe(true);
    expect(isItemActive(item("builder"), "/build/developers", none, items)).toBe(false);
    expect(isItemActive(item("builder"), "/build/new", none, items)).toBe(true);
    expect(isItemActive(item("connections"), "/admin/integrations/catalog", none, items)).toBe(false);
    expect(isItemActive(item("my-apps"), "/apps/app-1/versions", none, items)).toBe(true);
  });
});
