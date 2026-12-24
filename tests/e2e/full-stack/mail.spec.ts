/**
 * Outbound mail, workflow webhooks and the works-council digest against the
 * running stack (contract §5 S12, §4 M8; ADR-0043, ADR-0056).
 *
 * Needs the mail overlay (`make mail-test-up`): Mailpit requires STARTTLS with
 * a certificate of a throw-away test CA that the gateway validates, and the
 * `workflow-sink` stub stands in for an n8n webhook over HTTPS. Runs only with
 * PAPAIA_STUDIO_E2E_MAIL=1.
 *
 * - An app sends a mail to an administrator-defined target; it arrives in
 *   Mailpit with the fixed sender and the app's marker, and the app's own
 *   export can be attached.
 * - The same send is refused once the frame has read data above the target's
 *   class, and for a target with recipients outside the organisation's mail
 *   domains (configuration and send time).
 * - An export of another app of the same session cannot be attached (RT-02).
 * - A workflow target receives the envelope with a gateway token the stub
 *   verifies against the gateway keys.
 * - M8: a works-council member who chose German gets the immediate digest for
 *   a new presentation: purpose and deadline, users of the app only as a
 *   number of at least k, a link to the feed, no personal data; exactly once.
 *
 * The egress tests use per-engine targets and apps and run in all three
 * engines. The digest test switches the size profile (tenant-wide), so it runs
 * in Chromium only and, like `ui-workscouncil.spec.ts` and the M8 block of
 * `release-02.spec.ts`, must not run in parallel with those files.
 */
import { randomInt } from "node:crypto";

import { expect, request as playwrightRequest, test, type APIRequestContext, type Browser } from "@playwright/test";

import { acquireTenantLock, Api, BASE_URL, IdpAdmin, putCatalog, requireStack, seedDemoConnector, seedIdentityProbe, signIn, stackEnv, TENANT_LOCK_WAIT_MS, USERS, type DevUser } from "./stack.ts";

test.describe.configure({ timeout: 300_000 });

const ENABLED = process.env["PAPAIA_STUDIO_E2E_MAIL"] === "1";
const MAILPIT_URL = process.env["PAPAIA_STUDIO_E2E_MAILPIT_URL"] ?? `http://127.0.0.1:${stackEnv("MAILPIT_HTTP_PORT") ?? "8025"}`;
const SINK_URL = process.env["PAPAIA_STUDIO_E2E_WORKFLOW_SINK_URL"] ?? `https://127.0.0.1:${stackEnv("WORKFLOW_SINK_PORT") ?? "8444"}`;
/** Mail domain of the development users (deploy/compose/keycloak). */
const DOMAIN = "papaia-studio.example";
const SENDER = "noreply@papaia-studio.example";
const COUNCIL_ADDRESS = `works-council@${DOMAIN}`;

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;

test.beforeAll(() => {
  test.skip(!ENABLED, "mail overlay not running (PAPAIA_STUDIO_E2E_MAIL=1, make mail-test-up)");
  requireStack();
});

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

interface MailSummary {
  ID: string;
  Subject: string;
  To: { Address: string }[];
  Created: string;
}
interface MailMessage {
  ID: string;
  Subject: string;
  From: { Address: string };
  To: { Address: string }[];
  Text: string;
  HTML: string;
  Attachments: { FileName: string; ContentType: string }[];
}
interface App {
  id: string;
  slug: string;
  releaseId: string;
}
type RpcAnswer = Awaited<ReturnType<Api["rpc"]>>;

async function mailpit(): Promise<APIRequestContext> {
  return playwrightRequest.newContext({ baseURL: MAILPIT_URL });
}

/** Messages to `address` (newest first), fully read. */
async function mailsTo(address: string): Promise<MailMessage[]> {
  const api = await mailpit();
  try {
    const list = (await (await api.get("/api/v1/messages?limit=200")).json()) as { messages: MailSummary[] };
    const ids = list.messages.filter((m) => m.To.some((t) => t.Address.toLowerCase() === address.toLowerCase())).map((m) => m.ID);
    const out: MailMessage[] = [];
    for (const id of ids) {
      out.push((await (await api.get(`/api/v1/message/${id}`)).json()) as MailMessage);
    }
    return out;
  } finally {
    await api.dispose();
  }
}

async function headersOf(id: string): Promise<Record<string, string[]>> {
  const api = await mailpit();
  try {
    return (await (await api.get(`/api/v1/message/${id}/headers`)).json()) as Record<string, string[]>;
  } finally {
    await api.dispose();
  }
}

async function sinkDeliveries(target: string): Promise<{ envelope: Record<string, unknown>; claims: Record<string, unknown> }[]> {
  // The stub's certificate comes from the throw-away test CA of the overlay.
  const api = await playwrightRequest.newContext({ baseURL: SINK_URL, ignoreHTTPSErrors: true });
  try {
    return ((await (await api.get(`/deliveries/${target}`)).json()) as { items: { envelope: Record<string, unknown>; claims: Record<string, unknown> }[] }).items;
  } finally {
    await api.dispose();
  }
}

/** Adds the development mail domain to the organisation's mail domains (four eyes). */
async function ensureInternalDomain(browser: Browser): Promise<void> {
  const admin = new Api(await signIn(browser, USERS.admin));
  try {
    const current = (await admin.json<{ settings: Record<string, unknown> }>("GET", "/api/v1/admin/settings")).settings;
    const domains = (current["internal_mail_domains"] as string[] | undefined) ?? [];
    if (domains.includes(DOMAIN)) {
      return;
    }
    const response = await admin.request("PUT", "/api/v1/admin/settings", { ...current, internal_mail_domains: [...domains, DOMAIN] });
    expect(response.status(), await response.text()).toBeLessThan(300);
    const pending = ((await response.json()) as { pending_change_id?: string | null }).pending_change_id;
    if (typeof pending === "string") {
      const second = new Api(await signIn(browser, USERS.admin2));
      const approved = await second.request("POST", `/api/v1/config-changes/${pending}:approve`);
      expect([200, 409], await approved.text()).toContain(approved.status());
      await second.page.context().close();
    }
  } finally {
    await admin.page.context().close();
  }
}

/** Applies an egress target through configuration as code and lets a second administrator approve it. */
async function putTarget(browser: Browser, name: string, spec: Record<string, unknown>): Promise<{ status: number; body: string }> {
  const admin = new Api(await signIn(browser, USERS.admin));
  try {
    const response = await admin.request("PUT", `/api/v1/config/egress-targets/${name}`, { spec: { target: name, ...spec } });
    const body = await response.text();
    if (response.status() < 300) {
      const change = (JSON.parse(body) as { change_id?: string | null }).change_id;
      if (typeof change === "string") {
        const second = new Api(await signIn(browser, USERS.admin2));
        const approved = await second.request("POST", `/api/v1/config-changes/${change}:approve`);
        expect([200, 409], await approved.text()).toContain(approved.status());
        await second.page.context().close();
      }
    }
    return { status: response.status(), body };
  } finally {
    await admin.page.context().close();
  }
}

const REVIEWER_FOR: Readonly<Record<string, DevUser>> = {
  team_reviewer: USERS.reviewer,
  data_owner: USERS.dataOwner,
  iso: USERS.iso,
  dpo: USERS.dpo,
};

/** Creates an app from inline files, names owners, requests a release and approves every required role. */
async function releasedApp(browser: Browser, author: Api, slug: string, name: string, manifest: string): Promise<App> {
  const index = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>${name}</title></head><body><main><h1>${name}</h1></main></body></html>\n`;
  const created = await author.json<{ id: string }>("POST", "/api/v1/apps", {
    slug,
    name,
    team: "purchasing",
    files: [
      { path: "papaia-studio.yaml", content_base64: Buffer.from(manifest).toString("base64") },
      { path: "index.html", content_base64: Buffer.from(index).toString("base64") },
    ],
    via: "ui",
  });
  const deputyPage = await signIn(browser, USERS.authorQ2);
  const deputy = (await new Api(deputyPage).json<{ sub: string }>("GET", "/api/v1/me")).sub;
  await deputyPage.context().close();
  const self = (await author.json<{ sub: string }>("GET", "/api/v1/me")).sub;
  await author.json("PUT", `/api/v1/apps/${created.id}/owners`, { accountable: self, deputy });
  const release = await author.json<{ status: string }>("POST", `/api/v1/apps/${created.id}/releases`, { draft: "main" });
  if (release.status === "pending_review") {
    const firstPage = await signIn(browser, USERS.reviewer);
    const queue = await new Api(firstPage).json<{ items: { id: string; app_slug: string; required_roles: string[] }[] }>("GET", "/api/v1/reviews");
    await firstPage.context().close();
    let review = queue.items.find((r) => r.app_slug === slug);
    if (review === undefined) {
      const isoPage = await signIn(browser, USERS.iso);
      review = (await new Api(isoPage).json<{ items: { id: string; app_slug: string; required_roles: string[] }[] }>("GET", "/api/v1/reviews")).items.find((r) => r.app_slug === slug);
      await isoPage.context().close();
    }
    expect(review, `review of ${slug}`).toBeDefined();
    for (const role of review?.required_roles ?? []) {
      const reviewer = REVIEWER_FOR[role];
      expect(reviewer, `a development user for the review role ${role}`).toBeDefined();
      const page = await signIn(browser, reviewer ?? USERS.reviewer);
      const approved = await new Api(page).request("POST", `/api/v1/reviews/${review?.id ?? ""}:approve`, { role, comment: "Targets, classes and purpose checked for the mail suite." });
      expect(approved.status(), await approved.text()).toBeLessThan(300);
      await page.context().close();
    }
  }
  await expect
    .poll(async () => (await author.json<{ items: { status: string; promoted_at: string | null }[] }>("GET", `/api/v1/apps/${created.id}/releases`)).items[0]?.promoted_at ?? null, { timeout: 20_000 })
    .not.toBeNull();
  const launch = await author.json<{ app_id: string; release_id: string }>("GET", `/api/v1/apps/${slug}/launch`);
  return { id: launch.app_id, slug, releaseId: launch.release_id };
}

function expectRefused(answer: RpcAnswer, code: string, reason: string): void {
  expect(answer.ok, JSON.stringify(answer)).toBe(false);
  expect(answer.error?.code).toBe(code);
  expect(JSON.stringify(answer.error)).toContain(reason);
}

// ---------------------------------------------------------------------------
// S12: app mail and workflow webhooks
// ---------------------------------------------------------------------------

test.describe("S12: outbound mail and workflows", () => {
  // One set of targets and apps per engine: the tests share them.
  test.describe.configure({ mode: "serial" });
  let author: Api;
  let mailer: App;
  let exporter: App;
  let internalTarget = "";
  let externalTarget = "";
  let hookTarget = "";
  let recipient = "";
  let mailerName = "";

  test.beforeAll(async ({ browser, browserName }) => {
    const tag = `${browserName.slice(0, 2)}${run}`;
    internalTarget = `mail-int-${tag}`;
    externalTarget = `mail-ext-${tag}`;
    hookTarget = `hook-${tag}`;
    recipient = `purchasing-${tag}@${DOMAIN}`;

    const adminPage = await signIn(browser, USERS.admin);
    await seedDemoConnector(new Api(adminPage));
    await adminPage.context().close();
    await ensureInternalDomain(browser);

    // Recipients outside the organisation may get at most the preset's
    // external mail class (internal by default): refused at configuration time.
    const tooOpen = await putTarget(browser, `mail-bad-${tag}`, { channel: "mail", recipients: ["partner@partner.example"], max_class: "personal" });
    expect(tooOpen.status, tooOpen.body).toBe(422);
    expect(tooOpen.body).toContain("egress_class_exceeds_mail_max");

    for (const [name, spec] of [
      [internalTarget, { channel: "mail", recipients: [recipient], max_class: "internal", max_per_hour: 30 }],
      [externalTarget, { channel: "mail", recipients: [`partner-${tag}@partner.example`], max_class: "internal" }],
      [hookTarget, { channel: "workflow", url: `https://workflow-sink:8443/hook/${hookTarget}`, max_class: "internal" }],
    ] as const) {
      const applied = await putTarget(browser, name, spec);
      expect(applied.status, applied.body).toBeLessThan(300);
    }

    author = new Api(await signIn(browser, USERS.authorQ3));
    const header = (slug: string, name: string): string[] => [
      "apiVersion: papaia-studio/v1",
      "kind: App",
      "metadata:",
      `  slug: ${slug}`,
      `  name: ${name}`,
      "  team: purchasing",
      "  purpose: Remind the purchasing mailbox of open requests",
      "  criticality: low",
      "spec:",
      "  runtime: static",
      "  entry: index.html",
      "  visibility:",
      "    reach: team",
      "    groups: [purchasing]",
      "  permissions:",
    ];
    const mailerSlug = `mailer-${tag}`.slice(0, 40);
    mailerName = `Mail probe ${tag}`;
    mailer = await releasedApp(
      browser,
      author,
      mailerSlug,
      mailerName,
      [
        ...header(mailerSlug, mailerName),
        "    - kind: tool",
        "      connector: demo",
        "      tools: [search_customers, get_customer]",
        "      access: read",
        "    - kind: export",
        "      formats: [csv]",
        "    - kind: egress",
        "      channel: mail",
        `      targets: [${internalTarget}, ${externalTarget}]`,
        "    - kind: egress",
        "      channel: workflow",
        `      targets: [${hookTarget}]`,
        "",
      ].join("\n"),
    );
    const exporterSlug = `exporter-${tag}`.slice(0, 40);
    exporter = await releasedApp(
      browser,
      author,
      exporterSlug,
      `Export probe ${tag}`,
      [...header(exporterSlug, `Export probe ${tag}`), "    - kind: export", "      formats: [csv]", ""].join("\n"),
    );
  });

  test.afterAll(async () => {
    await author.page.context().close();
  });

  test("an app mails a fixed internal target over STARTTLS, with its own export attached", async () => {
    await author.newFrame(mailer);
    const read = await author.rpc(mailer, "data.call", { connector: "demo", tool: "search_customers", args: { limit: 3 } });
    expect(read.ok, JSON.stringify(read)).toBe(true);
    const exported = await author.rpc(mailer, "export.create", { format: "csv", rows: [{ request: "2026-117", status: "open" }], filename: "open-requests" });
    expect(exported.ok, JSON.stringify(exported)).toBe(true);
    const exportId = (exported.result as { export_id: string }).export_id;
    const subject = `Open purchase requests ${run}`;
    const sent = await author.rpc(mailer, "egress.send", {
      channel: "mail",
      target: internalTarget,
      payload: { subject, text: "Request 2026-117 is waiting for your approval in the purchase app.", attachments: [exportId] },
    });
    expect(sent.ok, JSON.stringify(sent)).toBe(true);
    expect(sent.result).toEqual({ delivered: true, recipients: 1 });

    let mail: MailMessage | undefined;
    await expect
      .poll(async () => {
        mail = (await mailsTo(recipient)).find((m) => m.Subject === subject);
        return mail !== undefined;
      }, { timeout: 30_000 })
      .toBe(true);
    expect(mail?.From.Address).toBe(SENDER);
    expect(mail?.HTML ?? "").toBe("");
    expect(mail?.Text).toContain("Request 2026-117");
    // The footer names the app, so recipients can tell where the mail came from.
    expect(mail?.Text).toContain(mailerName);
    expect(mail?.Attachments).toHaveLength(1);
    expect(mail?.Attachments[0]?.ContentType).toMatch(/^text\/csv/u);
    const headers = await headersOf(mail?.ID ?? "");
    expect(headers["Auto-Submitted"]).toEqual(["auto-generated"]);
    expect(headers["X-Papaia-Studio-App"]).toEqual([mailer.slug]);
  });

  test("a send is refused when the frame read data above the target's class", async () => {
    await author.newFrame(mailer);
    const read = await author.rpc(mailer, "data.call", { connector: "demo", tool: "get_customer", args: { customer_id: "C-0001" } });
    expect(read.ok, JSON.stringify(read)).toBe(true);
    const sent = await author.rpc(mailer, "egress.send", { channel: "mail", target: internalTarget, payload: { subject: `Customer ${run}`, text: "Contact details" } });
    expectRefused(sent, "data_class", "egress_label");
    expect((await mailsTo(recipient)).some((m) => m.Subject === `Customer ${run}`)).toBe(false);
  });

  test("recipients outside the organisation's mail domains get nothing above their class", async () => {
    await author.newFrame(mailer);
    expect((await author.rpc(mailer, "data.call", { connector: "demo", tool: "get_customer", args: { customer_id: "C-0002" } })).ok).toBe(true);
    const sent = await author.rpc(mailer, "egress.send", { channel: "mail", target: externalTarget, payload: { subject: `Partner ${run}`, text: "Contact details" } });
    expectRefused(sent, "data_class", "egress_label");
  });

  test("RT-02: an export of another app of the same session cannot be attached", async () => {
    await author.newFrame(exporter);
    const exported = await author.rpc(exporter, "export.create", { format: "csv", rows: [{ secret: `other-${run}` }], filename: "other-app" });
    expect(exported.ok, JSON.stringify(exported)).toBe(true);
    const foreign = (exported.result as { export_id: string }).export_id;
    await author.newFrame(mailer);
    const sent = await author.rpc(mailer, "egress.send", {
      channel: "mail",
      target: internalTarget,
      payload: { subject: `Foreign export ${run}`, text: "Attached", attachments: [foreign] },
    });
    expectRefused(sent, "invalid_params", "attachment_unknown");
    expect((await mailsTo(recipient)).some((m) => m.Subject === `Foreign export ${run}`)).toBe(false);
  });

  test("a workflow target receives the envelope with a token the workflow verifies", async () => {
    await author.newFrame(mailer);
    const sent = await author.rpc(mailer, "egress.send", { channel: "workflow", target: hookTarget, payload: { request: `2026-${run}`, amount: 1250.5 } });
    expect(sent.ok, JSON.stringify(sent)).toBe(true);
    expect(sent.result).toEqual({ delivered: true, status: 204 });
    const items = await sinkDeliveries(hookTarget);
    expect(items).toHaveLength(1);
    expect(items[0]?.envelope).toMatchObject({ app_id: mailer.id, release_id: mailer.releaseId, payload: { request: `2026-${run}`, amount: 1250.5 } });
    expect(items[0]?.claims).toMatchObject({ aud: `egress:workflow/${hookTarget}`, ty_app: mailer.id });
  });
});

// ---------------------------------------------------------------------------
// M8: works-council digest
// ---------------------------------------------------------------------------

/** Proposes the size profile and lets a second person (or the works council, RT-10) activate it. */
async function setProfile(browser: Browser, worksCouncil: boolean): Promise<string> {
  const admin = new Api(await signIn(browser, USERS.admin));
  const admin2 = new Api(await signIn(browser, USERS.admin2));
  try {
    const proposed = await admin.request("PUT", "/api/v1/admin/profile", { size_profile: "midsize", works_council_present: worksCouncil });
    expect(proposed.status(), await proposed.text()).toBeLessThan(300);
    const profile = (await proposed.json()) as { pending_policy_id: string | null };
    if (profile.pending_policy_id !== null) {
      const second = await admin2.request("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
      if (second.status() === 403 && (await second.text()).includes("works_council_approval_required")) {
        const council = new Api(await signIn(browser, USERS.worksCouncil));
        await council.json("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
        await council.page.context().close();
      } else {
        expect(second.status(), await second.text()).toBeLessThan(300);
      }
    }
    return (await admin.json<{ preset_name: string }>("GET", "/api/v1/admin/profile")).preset_name;
  } finally {
    await admin.page.context().close();
    await admin2.page.context().close();
  }
}

test.describe("M8: works-council mail digest", () => {
  test.describe.configure({ mode: "serial" });
  let presetBefore = "";
  let releaseTenant: (() => void) | undefined;

  test.beforeAll(async ({ browserName }) => {
    if (browserName !== "chromium" || !ENABLED) {
      return;
    }
    test.info().setTimeout(test.info().timeout + TENANT_LOCK_WAIT_MS);
    releaseTenant = await acquireTenantLock();
  });

  test.beforeEach(({ browserName }) => {
    test.skip(browserName !== "chromium", "tenant-wide profile and feed; one engine at a time");
  });

  test.afterAll(async ({ browser, browserName }) => {
    try {
      if (browserName !== "chromium" || presetBefore === "") {
        return;
      }
      const council = new Api(await signIn(browser, USERS.worksCouncil));
      await council.json("PUT", "/api/v1/works-council/digest", { enabled: true, cadence: "weekly", immediate: true, locale: null });
      await council.page.context().close();
      expect(await setProfile(browser, presetBefore === "codetermined")).toBe(presetBefore);
    } finally {
      releaseTenant?.();
    }
  });

  test("a member gets the immediate digest for a new presentation, in German, once", async ({ browser }) => {
    await ensureInternalDomain(browser);
    const probe = new Api(await signIn(browser, USERS.admin));
    presetBefore = (await probe.json<{ preset_name: string }>("GET", "/api/v1/admin/profile")).preset_name;
    await probe.page.context().close();
    expect(await setProfile(browser, true)).toBe("codetermined");

    // The member opens the feed: the gateway passes the verified address of
    // the sign-in with works-council requests only, and the console shows it masked.
    const page = await signIn(browser, USERS.worksCouncil);
    const council = new Api(page);
    await page.goto("/compliance/works-council");
    await expect(page.getByRole("heading", { name: "Mail reminder" })).toBeVisible();
    const card = page.locator("main");
    await expect(card.getByText("w…@papaia-studio.example", { exact: false })).toBeVisible();
    const saved = page.waitForResponse((r) => r.url().endsWith("/api/v1/works-council/digest") && r.request().method() === "PUT");
    await card.getByRole("combobox", { name: "Language of the mail" }).selectOption("de");
    expect((await saved).status()).toBe(200);
    await expect(page.getByText("Mail settings saved.")).toBeVisible();
    const settings = await council.json<{ address_known: boolean; enabled: boolean; immediate: boolean; locale: string | null }>("GET", "/api/v1/works-council/digest");
    expect(settings).toMatchObject({ address_known: true, enabled: true, immediate: true, locale: "de" });

    // A release that reads employee figures is presented to the works council.
    const appName = `Shift cover ${run}`;
    const viewPurpose = `Absence figures per department (mail ${run})`;
    const adminApi = new Api(await signIn(browser, USERS.admin));
    const ownerSub = await new IdpAdmin().userId(USERS.dataOwner);
    await seedIdentityProbe(adminApi, ownerSub);
    const viewName = `wc-mail-${run}`.slice(0, 60);
    await putCatalog(adminApi, `/api/v1/views/${viewName}`, {
      name: viewName,
      source: "idp-probe",
      query: "/views/invoice-kpis",
      rows_path: "rows",
      columns: ["kpi", "current", "n"],
      k_column: "n",
      aggregating: true,
      k_min: 7,
      data_class: "employee",
      owner: ownerSub,
      purpose: viewPurpose,
    });
    await adminApi.page.context().close();
    const author = new Api(await signIn(browser, USERS.authorQ3));
    const slug = `wcmail-${run}`.slice(0, 40);
    const manifest = [
      "apiVersion: papaia-studio/v1",
      "kind: App",
      "metadata:",
      `  slug: ${slug}`,
      `  name: ${appName}`,
      "  team: purchasing",
      "  purpose: Plan shift cover from aggregated absence figures",
      "  purpose_category: absence_statistics_aggregated",
      "spec:",
      "  runtime: static",
      "  entry: index.html",
      "  visibility:",
      "    reach: team",
      "    groups: [purchasing]",
      "  permissions:",
      "    - kind: view",
      `      view: ${viewName}`,
      "",
    ].join("\n");
    const index = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Cover</title></head><body><main><h1>Cover</h1></main></body></html>\n';
    const app = await author.json<{ id: string }>("POST", "/api/v1/apps", {
      slug,
      name: appName,
      team: "purchasing",
      files: [
        { path: "papaia-studio.yaml", content_base64: Buffer.from(manifest).toString("base64") },
        { path: "index.html", content_base64: Buffer.from(index).toString("base64") },
      ],
      via: "ui",
    });
    const deputyPage = await signIn(browser, USERS.authorQ2);
    const deputy = (await new Api(deputyPage).json<{ sub: string }>("GET", "/api/v1/me")).sub;
    await deputyPage.context().close();
    await author.json("PUT", `/api/v1/apps/${app.id}/owners`, { accountable: (await author.json<{ sub: string }>("GET", "/api/v1/me")).sub, deputy });
    await author.json("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
    await author.page.context().close();

    let itemId = "";
    await expect
      .poll(async () => {
        const items = (await council.json<{ items: { id: string; app: { slug: string } }[] }>("GET", "/api/v1/works-council/feed")).items;
        itemId = items.find((i) => i.app.slug === slug)?.id ?? "";
        return itemId;
      }, { timeout: 15_000 })
      .not.toBe("");

    // The control plane composes, the gateway delivers over STARTTLS.
    const ofThisItem = async (): Promise<MailMessage[]> => (await mailsTo(COUNCIL_ADDRESS)).filter((m) => m.Subject.startsWith("Betriebsrat: ") && m.Subject.includes("neue Vorlage") && m.Text.includes(appName));
    await expect.poll(async () => (await ofThisItem()).length, { timeout: 90_000, intervals: [2_000] }).toBeGreaterThan(0);
    const [mail] = await ofThisItem();
    expect(mail?.From.Address).toBe(SENDER);
    expect(mail?.HTML ?? "").toBe("");
    const text = mail?.Text ?? "";
    expect(text).toContain("Abwesenheitsstatistik (zusammengefasst)");
    expect(text).toMatch(/Frist endet am \d{4}-\d{2}-\d{2}/u);
    expect(text).toMatch(/Nutzende der App: (weniger als \d+|\d+|nicht bekannt)/u);
    const small = /Nutzende der App: (\d+)/u.exec(text);
    if (small?.[1] !== undefined) {
      expect(Number(small[1])).toBeGreaterThanOrEqual(5);
    }
    expect(text).toContain(`${BASE_URL}/compliance/works-council?item=${itemId}`);
    // No personal data: neither the author nor the data owner, nor the view's details.
    for (const forbidden of [USERS.authorQ3, USERS.dataOwner, "@", viewPurpose, viewName]) {
      expect(text, `mail text must not contain ${forbidden}`).not.toContain(forbidden);
    }
    const headers = await headersOf(mail?.ID ?? "");
    expect(headers["Auto-Submitted"]).toEqual(["auto-generated"]);
    expect(headers["X-Papaia-Studio-Notice"]).toEqual(["works-council-digest"]);

    // Idempotent: further scheduler and relay rounds send nothing more for it.
    await page.waitForTimeout(15_000);
    expect(await ofThisItem()).toHaveLength(1);

    // The trail records the settings change and the mail, without the address.
    const admin = new Api(await signIn(browser, USERS.admin));
    const sentEvents = (await admin.json<{ items: { body: { data?: Record<string, unknown> } }[] }>("GET", "/api/v1/trail?event_type=wc.digest_sent&limit=1000")).items;
    expect(sentEvents.some((e) => e.body.data?.["kind"] === "new_items" && e.body.data["locale"] === "de")).toBe(true);
    expect(JSON.stringify(sentEvents)).not.toContain(COUNCIL_ADDRESS);
    const changed = (await admin.json<{ items: unknown[] }>("GET", "/api/v1/trail?event_type=wc.digest_settings_changed&limit=1000")).items;
    expect(changed.length).toBeGreaterThan(0);
    await admin.page.context().close();

    // Opt-out in the console.
    await page.reload();
    await card.getByRole("switch", { name: "Send me mail reminders" }).click();
    await expect(page.getByText("Mail settings saved.").first()).toBeVisible();
    expect((await council.json<{ enabled: boolean }>("GET", "/api/v1/works-council/digest")).enabled).toBe(false);
    await page.context().close();
  });
});
