/**
 * Several apps of one origin on the home screen (ADR-0105), as the full
 * Chromium judges them: read over the DevTools protocol, with the manifests the
 * control plane writes. Runs in the project `mobile-chromium` only, because no
 * other browser reports its judgement.
 */
import { type BrowserContext, chromium, expect, type Page, test } from "@playwright/test";

import { ORDERS, PHONE_ORIGIN, STOCK } from "./config.ts";
import { open } from "./helpers.ts";

test.describe("installation as Chromium judges it", () => {
  interface AppManifest {
    readonly data?: string;
    readonly errors: readonly { readonly message: string }[];
  }

  // A profile of the full browser: the small headless shell knows nothing about
  // installing, and a private window (Playwright's usual context) refuses it.
  let context: BrowserContext;
  test.beforeEach(async () => {
    context = await chromium.launchPersistentContext("", { channel: "chromium", locale: "de-DE" });
  });
  test.afterEach(async () => {
    await context.close();
  });

  async function judged(page: Page): Promise<{ errors: string[]; manifest: AppManifest; id: string | undefined }> {
    const session = await page.context().newCDPSession(page);
    const { installabilityErrors } = await session.send("Page.getInstallabilityErrors");
    const manifest = (await session.send("Page.getAppManifest")) as AppManifest;
    const { appId } = await session.send("Page.getAppId");
    await session.detach();
    return { errors: installabilityErrors.map((error) => error.errorId), manifest, id: appId };
  }

  test("two apps on one origin are installable, each as an app of its own", async () => {
    const page = await context.newPage();
    await open(page, "de");
    await expect.poll(async () => (await judged(page)).id).toBe(`${PHONE_ORIGIN}/run/${ORDERS.id}`);
    const orders = await judged(page);
    expect(orders.errors).toEqual([]);
    expect(orders.manifest.errors).toEqual([]);
    expect(JSON.parse(orders.manifest.data ?? "{}")).toMatchObject({ name: "Aufträge", scope: "/a/orders/", start_url: "/a/orders/" });
    // The other app begins with the same letters and still is neither the same nor inside the first.
    await page.goto(`${PHONE_ORIGIN}/a/${STOCK.slug}/`);
    await expect.poll(async () => (await judged(page)).id).toBe(`${PHONE_ORIGIN}/run/${STOCK.id}`);
    const stock = await judged(page);
    expect(stock.errors).toEqual([]);
    expect(JSON.parse(stock.manifest.data ?? "{}")).toMatchObject({ name: "Lagerbestand", scope: "/a/orders-stock/" });
  });

  test("the manifest needs no session and says only what its address says", async () => {
    const page = await context.newPage();
    await open(page, "de");
    const href = await page.locator('link[rel="manifest"]').evaluate((link) => (link as HTMLLinkElement).href);
    expect(await page.locator('link[rel="manifest"]').getAttribute("crossorigin")).toBeNull();
    // Read without any cookie, as WebKit does (ADR-0115).
    const plain = await context.request.fetch(href, { headers: { cookie: "" } });
    expect(plain.status()).toBe(200);
    expect(await plain.json()).toMatchObject({ id: `/run/${ORDERS.id}`, name: "Aufträge", scope: "/a/orders/" });
    // Another name in the address is another manifest of nothing: an unknown app answers 404.
    const unknown = new URL(href);
    unknown.searchParams.set("app", "8d6f1c2e-0000-4000-8000-0000000000ff");
    expect((await context.request.fetch(unknown.href)).status()).toBe(404);
  });
});
