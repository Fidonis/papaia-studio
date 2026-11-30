/**
 * Site pre-run of the exfiltration suite (E-20, Ä-58).
 *
 * Runs as a setup project before the suite in the same browser: when the
 * browser does not see shell and app host as the sites the operating mode
 * expects, the mode is "nicht geprüft" (not checked). The setup then fails
 * and Playwright skips every test of the dependent suite, so no green test
 * can be read as proof for a mode that was not verified.
 */
import { expect, test as setup } from "@playwright/test";

import { EXPECTED_FETCH_SITE, ORIGIN_MODE, PROBE_ORIGIN, SHELL_API, SHELL_ORIGIN } from "./config.ts";

setup(`pre-run: the browser sees shell and app host as ${EXPECTED_FETCH_SITE} (site separation)`, async ({ page, request }) => {
  // A credentialed request from a page on the app host's name (same site,
  // other port) to the shell. Without this verdict the mode is not proven.
  await page.goto(`${PROBE_ORIGIN}/`);
  await expect(page).toHaveTitle("probed");
  const seen = async (): Promise<string[]> =>
    ((await (await request.get(`${SHELL_API}/__exfil/site-probe-seen`)).json()) as { seen: string[] }).seen;
  await expect
    .poll(seen, { message: `nicht geprüft: ${ORIGIN_MODE} needs Sec-Fetch-Site ${EXPECTED_FETCH_SITE} from ${PROBE_ORIGIN} to ${SHELL_ORIGIN}` })
    .toContain(EXPECTED_FETCH_SITE);
  expect(new Set(await seen()), "nicht geprüft: the browser gave another verdict for the same pair").toEqual(new Set([EXPECTED_FETCH_SITE]));
});
