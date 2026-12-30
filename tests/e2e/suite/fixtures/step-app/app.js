// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: Fidonis GmbH and contributors
//
// Fixture of the suite tests: shows the step this app serves and decides it.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";

/**
 * @param {string} id
 * @param {string} text
 */
function show(id, text) {
  const element = document.getElementById(id);
  if (element !== null) element.textContent = text;
}

/** @param {unknown} error */
function failed(error) {
  show("state", typeof error === "object" && error !== null && "code" in error ? String(error.code) : "error");
}

studio.task
  .context()
  .then((task) => {
    const input = /** @type {Record<string, unknown>} */ (task.input ?? {});
    show("item", String(input["item"] ?? ""));
    show("keys", Object.keys(input).sort().join(", "));
    show("state", task.state);
  })
  .catch(failed);

for (const button of document.querySelectorAll("button")) {
  button.addEventListener("click", () => {
    studio.task
      .complete({ decision: button.value })
      .then(() => {
        show("state", `entschieden: ${button.value}`);
      })
      .catch(failed);
  });
}
