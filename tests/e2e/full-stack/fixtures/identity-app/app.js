// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Identity app of the user-story suite (tests/e2e/full-stack). Calls the
// identity probe once per auth mode and the probe's data view, and writes
// what the downstream system reported as plain text.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";

/**
 * @param {string} id
 * @param {string} text
 */
function show(id, text) {
  const element = document.getElementById(id);
  if (element !== null) {
    element.textContent = text;
  }
}

/** @param {unknown} error */
function codeOf(error) {
  return typeof error === "object" && error !== null && "code" in error ? String(error.code) : "error";
}

/** @param {string} connector @param {string} prefix */
async function readTool(connector, prefix) {
  try {
    const result = /** @type {{ seen?: { sub?: unknown }, records?: { id?: unknown }[] }} */ (
      await studio.data.call(connector, "team_records", {})
    );
    show(`${prefix}-sub`, String(result.seen?.sub ?? ""));
    show(`${prefix}-records`, (result.records ?? []).map((r) => String(r.id)).join(" "));
  } catch (error) {
    show(`${prefix}-sub`, `denied: ${codeOf(error)}`);
  }
}

async function readView() {
  try {
    const result = /** @type {{ rows: Record<string, unknown>[] }} */ (await studio.data.view("idp-team-summary"));
    const first = result.rows[0] ?? {};
    show("view-identity", `service=${String(first["seen_service"])} user=${String(first["seen_user"])}`);
  } catch (error) {
    show("view-identity", `denied: ${codeOf(error)}`);
  }
}

async function load() {
  await readTool("idp-sts", "sts");
  await readTool("idp-tx", "tx");
  await readView();
}

document.getElementById("reload")?.addEventListener("click", () => void load());
await load();
document.body.dataset["ready"] = "true";
