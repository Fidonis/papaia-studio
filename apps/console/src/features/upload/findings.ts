/**
 * How the import report is presented (contract §4 M5): which findings are
 * shown, and the extra facts that belong to each.
 *
 * The core checks are deliberately independent of each other, so one line of
 * code can trip two of them. `fetch("https://erp.example.com/…")` is both a
 * network call (`js.network_api`) and an external address (`url.external`).
 * Shown side by side, the second one tells a person to download the "file"
 * into vendor/, which is wrong for an API endpoint and doubles the work list.
 * The network finding already covers the address: once the call goes through
 * the platform SDK, the address disappears with it. The console therefore
 * folds such an address into the network finding instead of listing it on its
 * own. The server report is not changed; this is presentation only, and the
 * release gate still counts on the server's report.
 */
import type { CheckFinding } from "../../api/types";

/** Codes whose `detail` is the host of an external address. */
const URL_CODES: ReadonlySet<string> = new Set(["url.external", "url.external_link"]);
/** Codes whose `detail` is a risk tier (G, T, H, K). */
const TIER_CODES: ReadonlySet<string> = new Set(["risk.tier", "risk.tier_blocked"]);

const sameSpot = (a: CheckFinding, b: CheckFinding): boolean => a.file === b.file && a.line === b.line && a.line !== null;

/** Whether `finding` is an external address already reported as a network call on the same line. */
export function isCoveredAddress(finding: CheckFinding, all: readonly CheckFinding[]): boolean {
  return finding.code === "url.external" && all.some((other) => other.code === "js.network_api" && sameSpot(other, finding));
}

/** The findings to show: covered addresses are folded into their network finding. */
export function presentedFindings(findings: readonly CheckFinding[]): readonly CheckFinding[] {
  return findings.filter((finding) => !isCoveredAddress(finding, findings));
}

/** Hosts folded into a network finding (empty for every other finding). */
export function foldedHosts(finding: CheckFinding, all: readonly CheckFinding[]): readonly string[] {
  if (finding.code !== "js.network_api") return [];
  const hosts = all.filter((other) => isCoveredAddress(other, all) && sameSpot(other, finding)).map((other) => other.detail ?? "");
  return [...new Set(hosts.filter((host) => host !== ""))];
}

/** Severity counts of the presented findings, for the traffic light above the list. */
export function presentedCounts(findings: readonly CheckFinding[]): Readonly<Record<"info" | "warn" | "block", number>> {
  const counts = { info: 0, warn: 0, block: 0 };
  for (const finding of findings) counts[finding.severity] += 1;
  return counts;
}

/** What the `detail` of a finding means, so it can be labelled instead of shown raw. */
export type DetailKind = "host" | "tier" | "other";

export function detailKind(finding: CheckFinding): DetailKind {
  if (URL_CODES.has(finding.code)) return "host";
  if (TIER_CODES.has(finding.code)) return "tier";
  return "other";
}

/**
 * Whether the automatic "move inline script into a module" fix would break
 * inline handlers in the same file. A module does not put its functions on
 * `window`, so `onclick="laden()"` stops finding `laden` after the move and
 * the button silently does nothing.
 */
export function scriptFixBreaksHandlers(finding: CheckFinding, all: readonly CheckFinding[]): readonly CheckFinding[] {
  if (finding.code !== "html.inline_script") return [];
  return all.filter((other) => other.code === "html.inline_handler" && other.file === finding.file);
}

/** Findings worth handing to a chat assistant: everything that blocks or warns. */
export function actionable(findings: readonly CheckFinding[]): readonly CheckFinding[] {
  return findings.filter((finding) => finding.severity !== "info");
}
