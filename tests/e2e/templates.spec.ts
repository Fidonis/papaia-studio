/**
 * The starter apps (templates/), loaded exactly as the platform would
 * load them: from the app-host origin under the app CSP, inside the
 * sandboxed iframe, talking to the emulated gateway through the production
 * bridge, with the template's own fixtures (fixtures/gateway.json).
 *
 * Each template must start without console errors or CSP violations, work
 * end to end through the SDK, and have no WCAG 2.1 AA violations that axe
 * can detect.
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type FrameLocator, type Page } from "@playwright/test";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

import { gatewayCalls, openApp, shellState } from "./harness/helpers.ts";

const TEMPLATES = [
  "form-approval",
  "kpi-dashboard",
  "calculator",
  "document-search",
  "checklist",
  "summary-assistant",
  "form-capture",
  "datev-deadlines",
  "shift-checklist",
  "christmas-bingo",
] as const;

/** Opens a template and collects console errors from the shell and the frame. */
async function openTemplate(page: Page, name: (typeof TEMPLATES)[number], capture?: "cancel"): Promise<{ frame: FrameLocator; errors: string[] }> {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") {
      errors.push(message.text());
    }
  });
  page.on("pageerror", (error) => errors.push(error.message));
  const frame = await openApp(page, { app: `templates/${name}`, ...(capture === undefined ? {} : { capture }) });
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true");
  return { frame, errors };
}

for (const name of TEMPLATES) {
  test.describe(`${name}: baseline`, () => {
    test("starts without errors and connects through the bridge", async ({ page }) => {
      const { errors } = await openTemplate(page, name);
      expect(errors).toEqual([]);
      // `connected` is sampled by the shell every 50 ms.
      await expect.poll(async () => (await shellState(page)).connected).toBe(true);
      const state = await shellState(page);
      expect(state.securityEvents).toEqual([]);
      expect(state.titles.length).toBe(1);
    });

    test("reflows at 320 CSS pixels without horizontal scrolling (WCAG 1.4.10)", async ({ page }) => {
      await page.setViewportSize({ width: 320, height: 640 });
      const { frame } = await openTemplate(page, name);
      const overflow = await frame.locator("html").evaluate((root) => root.scrollWidth - root.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
    });

    test("has no detectable WCAG 2.1 AA violations", async ({ page }) => {
      await openTemplate(page, name);
      const results = await new AxeBuilder({ page })
        .include("#app-frame")
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      const summary = results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
      expect(summary).toEqual([]);
    });
  });
}

/** Templates rendered by the block runtime. */
const BLOCK_TEMPLATES = ["management-dashboard", "wall-display", "voice-app"] as const;

for (const name of BLOCK_TEMPLATES) {
  test.describe(`${name}: block runtime`, () => {
    for (const colorScheme of ["light", "dark"] as const) {
      test(`shows its figures without errors, reflows and is accessible (${colorScheme})`, async ({ page }, info) => {
        await page.emulateMedia({ colorScheme });
        const errors: string[] = [];
        page.on("console", (message) => {
          if (message.type() === "error") errors.push(message.text());
        });
        page.on("pageerror", (error) => errors.push(error.message));
        const frame = await openApp(page, { app: `templates/${name}` });
        await expect(frame.locator(".pb-block").first()).toBeVisible();
        await expect(frame.locator(".pb-state-loading")).toHaveCount(0);
        await expect(frame.locator(".pb-state-error")).toHaveCount(0);
        expect((await shellState(page)).securityEvents).toEqual([]);
        expect(errors).toEqual([]);
        await info.attach(name, { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
        // axe reads the stylesheets again, which the app CSP refuses: its errors are not the app's.
        const results = await new AxeBuilder({ page }).include("#app-frame").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
        expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
        await page.setViewportSize({ width: 320, height: 640 });
        expect(await frame.locator("html").evaluate((root) => root.scrollWidth - root.clientWidth)).toBeLessThanOrEqual(0);
      });
    }
  });
}

test("voice-app: a typed command opens a page", async ({ page }) => {
  const frame = await openApp(page, { app: "templates/voice-app" });
  const bar = frame.locator(".pb-voice");
  const title = frame.locator(".pb-title");
  const first = await title.textContent();
  const other = await frame.locator(".pb-tab:not(.pb-tab-active)").first().textContent();
  await bar.locator("input").fill(other ?? "");
  await bar.locator("input").press("Enter");
  await expect(title).toHaveText(other ?? "");
  expect(other).not.toBe(first);
});

test.describe("form-capture", () => {
  // The fixture user is German (de-DE), so the template speaks German.
  test("asks the shell for a photo, reads it back and shows it (S6)", async ({ page }) => {
    const { frame, errors } = await openTemplate(page, "form-capture");
    await frame.getByRole("button", { name: "Foto hinzufügen: Keine Leckagen oder losen Teile" }).click();
    await expect(frame.locator("#status")).toHaveText("Foto zu „Keine Leckagen oder losen Teile“ hinzugefügt.");
    const image = frame.getByRole("img", { name: "Foto zu: Keine Leckagen oder losen Teile" });
    await expect(image).toBeVisible();
    // The photo came from the gateway as a JPEG blob, never from a camera in the frame.
    expect(await image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(16);
    expect((await shellState(page)).captures).toEqual([2048]);
    expect((await gatewayCalls(page)).map((c) => c.method)).toContain("media.read");
    expect(errors).toEqual([]);
  });

  test("treats a closed photo dialog as no photo, not as an error", async ({ page }) => {
    const { frame } = await openTemplate(page, "form-capture", "cancel");
    await frame.getByRole("button", { name: "Foto hinzufügen: Schutzabdeckungen vorhanden" }).click();
    await expect(frame.locator("#status")).toHaveText("Kein Foto aufgenommen.");
    await expect(frame.getByRole("img")).toHaveCount(0);
  });
});

test.describe("form-approval", () => {
  test("submits, validates, approves and exports requests", async ({ page }) => {
    const { frame } = await openTemplate(page, "form-approval");
    const rows = frame.locator("#rows tr");
    await expect(rows).toHaveCount(2);

    await frame.getByRole("button", { name: "Submit request" }).click();
    await expect(frame.locator("#title-error")).toHaveText("Please enter a title.");
    await expect(frame.getByLabel("Title")).toHaveAttribute("aria-invalid", "true");

    await frame.getByLabel("Title").fill("Standing desk");
    await frame.getByLabel("Category").selectOption("hardware");
    await frame.getByLabel("Amount (EUR)").fill("1,250.50");
    await frame.getByRole("button", { name: "Submit request" }).click();
    await expect(frame.locator("#status")).toHaveText("Request submitted.");
    await expect(rows).toHaveCount(3);
    await expect(frame.getByRole("cell", { name: "Standing desk", exact: true })).toBeVisible();
    await expect(frame.getByRole("cell", { name: "€1,250.50" })).toBeVisible();

    await frame.getByRole("button", { name: "Approve request: Accessibility testing course" }).click();
    const dialog = frame.getByRole("dialog", { name: "Approve request" });
    await expect(dialog).toBeVisible();
    await dialog.getByLabel("Note (optional)").fill("Fits the training budget.");
    await dialog.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(frame.locator("#status")).toHaveText("Request approved.");
    await expect(rows).toHaveCount(2);

    await frame.getByLabel("Show").selectOption("approved");
    await expect(frame.getByRole("cell", { name: "Accessibility testing course", exact: true })).toBeVisible();

    await frame.getByRole("button", { name: "Export CSV" }).click();
    await expect(frame.locator("#status")).toHaveText("Export approval-requests.csv created.");
    const state = await shellState(page);
    expect(state.downloads).toEqual([expect.objectContaining({ filename: "approval-requests.csv", format: "csv" })]);
    // The session-bound download URL stays in the shell.
    expect(await frame.locator("body").innerHTML()).not.toContain("data:text/csv");
  });
});

test.describe("kpi-dashboard", () => {
  test("renders key figures, an accessible chart and the data table", async ({ page }) => {
    const { frame } = await openTemplate(page, "kpi-dashboard");
    await expect(frame.locator(".kpi")).toHaveCount(4);
    await expect(frame.locator('[data-kpi="revenue"] .kpi-value')).toHaveText(/^1\.284\.500\s€$/u);
    await expect(frame.locator('[data-kpi="revenue"] .kpi-delta')).toContainText("(besser)");
    await expect(frame.locator('[data-kpi="overdue_amount"] .kpi-delta')).toContainText("(schlechter)");

    await expect(frame.getByRole("img", { name: "Umsatz pro Monat, letzte 12 Monate" })).toBeVisible();
    await expect(frame.locator("#chart rect.bar")).toHaveCount(12);

    await frame.getByText("Werte als Tabelle anzeigen").click();
    await expect(frame.locator("#rows tr")).toHaveCount(12);

    await frame.getByRole("button", { name: "Als CSV exportieren" }).click();
    await expect(frame.locator("#status")).toHaveText("Export invoice-kpis.csv erstellt.");
    expect((await gatewayCalls(page)).map((call) => call.method)).toEqual(["user.me", "data.view", "export.create"]);
  });
});

test.describe("calculator", () => {
  test("calculates in the user's number format, validates and copies", async ({ page }) => {
    const { frame } = await openTemplate(page, "calculator");
    await expect(frame.getByLabel("Netto-Einzelpreis (EUR)")).toHaveValue("249,99");
    await expect(frame.locator("#payable")).toHaveText(/^787,15\s€$/u);
    await expect(frame.locator("#vat_amount")).toHaveText(/^128,24\s€$/u);

    await frame.getByLabel("Menge").fill("2,375");
    await frame.getByLabel("Netto-Einzelpreis (EUR)").fill("85");
    await frame.getByLabel("Rabatt (%)").fill("0");
    await frame.getByLabel("Skonto (%)").fill("0");
    await frame.getByRole("button", { name: "Berechnen" }).click();
    await expect(frame.locator("#gross_total")).toHaveText(/^240,24\s€$/u);

    await frame.getByLabel("Netto-Einzelpreis (EUR)").fill("12,345");
    await frame.getByRole("button", { name: "Berechnen" }).click();
    await expect(frame.locator("#net_price-error")).toBeVisible();
    await expect(frame.getByLabel("Netto-Einzelpreis (EUR)")).toHaveAttribute("aria-invalid", "true");
    await expect(frame.getByLabel("Netto-Einzelpreis (EUR)")).toBeFocused();

    await frame.getByLabel("Netto-Einzelpreis (EUR)").fill("85");
    await frame.getByRole("button", { name: "Ergebnis kopieren" }).click();
    await expect(frame.locator("#status")).toHaveText("Ergebnis kopiert.");
    const [copied] = (await shellState(page)).clipboard;
    expect(copied).toMatch(/Brutto gesamt: 240,24\s€/u);
  });
});

test.describe("document-search", () => {
  test("searches, opens a document and mirrors the search in the deep link", async ({ page }) => {
    const { frame } = await openTemplate(page, "document-search");
    await frame.getByRole("searchbox", { name: "Search term" }).fill("a");
    await frame.getByRole("button", { name: "Search", exact: true }).click();
    await expect(frame.locator("#status")).toHaveText("Please enter at least two characters.");

    await frame.getByRole("searchbox", { name: "Search term" }).fill("invoice");
    await frame.getByRole("searchbox", { name: "Search term" }).press("Enter");
    await expect(frame.locator("#results li")).toHaveCount(2);
    await expect(frame.locator("#status")).toHaveText("2 documents found.");

    await frame.getByRole("button", { name: "Invoice 2026-0815 office supplies" }).click();
    const detail = frame.getByRole("region", { name: "Invoice 2026-0815 office supplies" });
    await expect(detail).toBeVisible();
    await expect(detail).toBeFocused();
    await expect(detail).toContainText("Net total 1,184.00 EUR");

    await frame.getByRole("searchbox", { name: "Search term" }).fill("zzz-no-match");
    await frame.getByRole("button", { name: "Search", exact: true }).click();
    await expect(frame.getByText("No documents found.")).toBeVisible();

    expect((await shellState(page)).navigations).toEqual(["/search?q=invoice", "/search?q=zzz-no-match"]);
  });
});

test.describe("checklist", () => {
  test("ticks, hides, adds and deletes steps", async ({ page }) => {
    const { frame } = await openTemplate(page, "checklist");
    const progress = frame.locator("#progress-label");
    await expect(progress).toHaveText("2 von 6 Schritten erledigt");
    await expect(frame.getByRole("heading", { name: "Before the first day" })).toBeVisible();

    await frame.getByLabel("Data protection briefing", { exact: true }).check();
    await expect(progress).toHaveText("3 von 6 Schritten erledigt");
    await expect(frame.locator("#status")).toHaveText("Schritt „Data protection briefing“ als erledigt markiert.");

    await frame.getByLabel("Erledigte Schritte ausblenden").check();
    await expect(frame.getByLabel("Order access badge", { exact: true })).toHaveCount(0);
    await expect(frame.getByLabel("Welcome round with the team", { exact: true })).toBeVisible();
    await frame.getByLabel("Erledigte Schritte ausblenden").uncheck();

    await frame.getByLabel("Schritt", { exact: true }).fill("Order name tags");
    await frame.getByLabel("Abschnitt", { exact: true }).fill("First week");
    await frame.getByRole("button", { name: "Hinzufügen" }).click();
    await expect(frame.getByLabel("Order name tags", { exact: true })).toBeVisible();
    await expect(progress).toHaveText("3 von 7 Schritten erledigt");

    page.once("dialog", (dialog) => {
      void dialog.accept();
    });
    await frame.getByRole("button", { name: "Schritt löschen: Order name tags" }).click();
    await expect(frame.getByLabel("Order name tags", { exact: true })).toHaveCount(0);
    await expect(progress).toHaveText("3 von 6 Schritten erledigt");
  });
});

test.describe("summary-assistant", () => {
  test("streams a summary through the gateway and copies it", async ({ page }) => {
    const { frame } = await openTemplate(page, "summary-assistant");
    const source = frame.getByLabel("Text to summarise");
    await source.fill("Too short.");
    await frame.getByRole("button", { name: "Summarise" }).click();
    await expect(frame.locator("#source-error")).toHaveText("Please paste at least 40 characters.");

    await source.fill(
      "The facility team informs all staff that the quarterly fire drill moves to 14 November. " +
        "It starts at 10:00 and takes about twenty minutes. Please leave through the nearest marked exit " +
        "and gather at the north car park.",
    );
    await frame.getByRole("button", { name: "Summarise" }).click();
    await expect(frame.locator("#status")).toHaveText("Summary complete.");
    await expect(frame.locator("#output")).toContainText("The facility team moves the quarterly fire drill to 14 November.");
    await expect(frame.locator("#output")).toHaveAttribute("aria-busy", "false");

    await frame.getByRole("button", { name: "Copy summary" }).click();
    await expect(frame.locator("#status")).toHaveText("Summary copied.");
    expect((await shellState(page)).clipboard[0]).toContain("Meeting point is the north car park.");
    expect((await gatewayCalls(page)).map((call) => call.method)).toEqual(["user.me", "llm.chat"]);
  });
});

test.describe("christmas-bingo", () => {
  // Calm mode: the glowing "Bingo!" button and the drawn-ball animation would
  // otherwise never be "stable" for clicks.
  test.use({ reducedMotion: "reduce" });

  type Lines = (card: readonly number[], isMarked: (n: number) => boolean) => readonly unknown[];
  async function completedLines(): Promise<Lines> {
    const url = pathToFileURL(join(resolve(import.meta.dirname, "..", "..", "templates"), "christmas-bingo", "bingo.js")).href;
    return ((await import(url)) as { completedLines: Lines }).completedLines;
  }

  async function axe(page: Page): Promise<string[]> {
    // `preload: false`: axe would otherwise fetch the stylesheets, which the
    // app CSP (connect-src 'none') rightly refuses and reports as errors.
    const results = await new AxeBuilder({ page })
      .include("#app-frame")
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .options({ preload: false })
      .analyze();
    return results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
  }

  // axe runs last in each test: after an axe run Firefox can crash the page on the next interaction.
  test("the host view has no detectable WCAG 2.1 AA violations", async ({ page }) => {
    const { frame } = await openTemplate(page, "christmas-bingo");
    await frame.getByRole("button", { name: "Neue Runde starten" }).click();
    await frame.getByRole("button", { name: /Notiert/u }).click();
    for (let i = 1; i <= 3; i += 1) {
      await frame.getByRole("button", { name: "Nächste Zahl ziehen" }).click();
      await expect(frame.locator("#host-progress")).toHaveText(`${String(i)} von 75 Zahlen gezogen`);
    }
    expect(await axe(page)).toEqual([]);
  });

  test("the player view has no detectable WCAG 2.1 AA violations and reflows at 320 px", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    const { frame } = await openTemplate(page, "christmas-bingo");
    // Join the fixture round, which already has twelve draws.
    await frame.getByLabel("Spitzname").fill("Keksmonster");
    await frame.getByRole("button", { name: "Karte holen" }).click();
    await expect(frame.locator("#player-ball .ball-number")).toHaveText("58");
    await expect(frame.locator("#bingo-card button.cell")).toHaveCount(24);
    const overflow = await frame.locator("html").evaluate((root) => root.scrollWidth - root.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    expect(await axe(page)).toEqual([]);
  });

  test("host draws, a player joins and calls bingo, the host checks and confirms it", async ({ page }) => {
    const lines = await completedLines();
    const { frame, errors } = await openTemplate(page, "christmas-bingo");
    // The fixture round is open and listed.
    await expect(frame.getByRole("radio", { name: /Zimtstern 17/u })).toBeChecked();

    // Host: start a round; the code is masked until revealed.
    await frame.getByRole("button", { name: "Neue Runde starten" }).click();
    const dialog = frame.getByRole("dialog", { name: "Ihr Spielleitungs-Code" });
    await expect(dialog).toBeVisible();
    await expect(frame.locator("#code-value")).toHaveText("••• •••");
    await dialog.getByRole("button", { name: "Code anzeigen" }).click();
    const code = (await frame.locator("#code-value").textContent())?.replace(/\s/gu, "") ?? "";
    expect(code).toMatch(/^\d{6}$/u);
    await dialog.getByRole("button", { name: /Notiert/u }).click();
    const round = ((await frame.locator("#host-round").textContent()) ?? "").replace(/^Runde „|“$/gu, "");
    await expect(frame.locator("#host-progress")).toHaveText("0 von 75 Zahlen gezogen");

    // Player: join the new round with a nickname.
    await frame.getByRole("button", { name: "Zur Startseite" }).click();
    await frame.getByRole("radio", { name: new RegExp(round, "u") }).check();
    await frame.getByRole("button", { name: "Karte holen" }).click();
    await expect(frame.locator("#nickname-error")).toHaveText("Bitte wählen Sie einen Spitznamen.");
    await frame.getByLabel("Spitzname").fill("  Rudi \u202e Rentier  ");
    await frame.getByRole("radio", { name: "🦌" }).check();
    await frame.getByRole("button", { name: "Karte holen" }).click();
    await expect(frame.getByRole("heading", { name: "Rudi Rentier" })).toBeVisible();
    const cells = frame.locator("#bingo-card button.cell");
    await expect(cells).toHaveCount(24);
    await expect(frame.getByRole("img", { name: "Freies Feld" })).toBeVisible();
    await expect(frame.getByRole("button", { name: "Bingo!" })).toBeDisabled();
    const card = await frame.locator("#bingo-card .cell").evaluateAll((els) => els.map((el) => Number((el as HTMLElement).dataset["n"] ?? 0)));

    // Tapping marks a cell; it does not count until the number is drawn.
    await cells.first().click();
    await expect(cells.first()).toHaveAttribute("aria-pressed", "true");
    await cells.first().click();

    // Host again: resume with the code and draw until the card has a line.
    await frame.getByRole("button", { name: "Runde verlassen" }).click();
    await expect(frame.getByRole("button", { name: /Zurück zu meiner Karte: 🦌 Rudi Rentier/u })).toBeVisible();
    await frame.getByText("Als Spielleitung fortsetzen").click();
    await frame.getByLabel("Runde", { exact: true }).selectOption({ label: round });
    await frame.getByRole("textbox", { name: "Spielleitungs-Code" }).fill("000000" === code ? "111111" : "000000");
    await frame.getByRole("button", { name: "Fortsetzen" }).click();
    await expect(frame.locator("#resume-error")).toHaveText("Der Code passt nicht zu dieser Runde.");
    await frame.getByRole("textbox", { name: "Spielleitungs-Code" }).fill(code);
    await frame.getByRole("button", { name: "Fortsetzen" }).click();
    await expect(frame.locator("#host-players")).toHaveText("1 Person spielt mit");

    const draw = frame.getByRole("button", { name: "Nächste Zahl ziehen" });
    const drawn = new Set<number>();
    for (let i = 1; i <= 75 && lines(card, (n) => drawn.has(n)).length === 0; i += 1) {
      await draw.click();
      await expect(frame.locator("#host-progress")).toHaveText(`${String(i)} von 75 Zahlen gezogen`);
      const number = Number(await frame.locator("#current-ball .ball-number").textContent());
      expect(drawn.has(number)).toBe(false);
      drawn.add(number);
    }
    await expect(frame.locator("#board-body td.drawn")).toHaveCount(drawn.size);

    // Player: the line is complete, call bingo.
    await frame.getByRole("button", { name: "Zur Startseite" }).click();
    await frame.getByRole("button", { name: /Zurück zu meiner Karte: 🦌 Rudi Rentier/u }).click();
    const bingo = frame.getByRole("button", { name: "Bingo!" });
    await expect(bingo).toBeEnabled();
    await bingo.click();
    await expect(frame.locator("#claim-state")).toHaveText(/wird geprüft/u);

    // Host: the call arrives with a valid verdict and is confirmed.
    await frame.getByRole("button", { name: "Runde verlassen" }).click();
    await frame.getByText("Als Spielleitung fortsetzen").click();
    await frame.getByLabel("Runde", { exact: true }).selectOption({ label: round });
    await frame.getByRole("textbox", { name: "Spielleitungs-Code" }).fill(code);
    await frame.getByRole("button", { name: "Fortsetzen" }).click();
    await expect(frame.locator("#claims .claim .verdict")).toHaveText(/^✓ Gültig: /u);
    await frame.getByRole("button", { name: "Bingo von Rudi Rentier bestätigen" }).click();
    await expect(frame.locator("#celebration-text")).toHaveText(/Rudi Rentier hat Bingo/u);
    await frame.getByRole("button", { name: "Weiter" }).click();
    await expect(frame.locator("#winners li")).toHaveCount(1);

    // Delete the round: every row of it is gone.
    page.once("dialog", (d) => void d.accept());
    await frame.getByRole("button", { name: "Runde löschen" }).click();
    await expect(frame.locator("#status")).toHaveText("Runde gelöscht.");
    await expect(frame.getByRole("radio", { name: new RegExp(round, "u") })).toHaveCount(0);

    // Only the app's own tables and the user's locale: no connector, view, model or export.
    const methods = new Set((await gatewayCalls(page)).map((call) => call.method));
    expect([...methods].sort()).toEqual(["app.info", "store.delete", "store.insert", "store.query", "store.update", "user.me"]);
    expect(errors).toEqual([]);
  });
});
