// Kill switch demo: one button that performs a gateway call and shows its
// outcome, plus a marker for the `killed` event. Used by kill.spec.ts.

import { studio } from "./vendor/papaia-studio-sdk/index.js";

const result = document.getElementById("result");
const marker = document.getElementById("killed-event");
let killedEvents = 0;

studio.on("killed", () => {
  killedEvents += 1;
  if (marker !== null) {
    marker.hidden = false;
    marker.dataset["count"] = String(killedEvents);
  }
});

document.getElementById("call")?.addEventListener("click", () => {
  void (async () => {
    try {
      const { rows } = await studio.store.query("notes");
      if (result !== null) {
        result.textContent = `ok: ${String(rows.length)} notes`;
      }
    } catch (error) {
      if (result !== null) {
        const code = typeof error === "object" && error !== null && "code" in error ? String(error.code) : "unknown";
        const name = error instanceof Error ? error.name : "unknown";
        result.textContent = `error: ${code} (${name})`;
      }
    }
  })();
});

void studio.user.me().then(() => {
  document.body.dataset["ready"] = "true";
});
