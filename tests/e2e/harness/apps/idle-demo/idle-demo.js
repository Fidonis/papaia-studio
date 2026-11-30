// Kiosk idle demo (UI-02): a form that a person fills in without any gateway
// call. Input inside the sandboxed frame must still count as activity for the
// shell's idle timer. The app only connects (it subscribes to `killed`); it
// never sends a request, so every activity the shell sees comes from the
// SDK's activity signal.

import { studio } from "./vendor/papaia-studio-sdk/index.js";

studio.on("killed", () => undefined);

const ticks = document.getElementById("ticks");
let count = 0;
document.getElementById("tick")?.addEventListener("click", () => {
  count += 1;
  if (ticks !== null) {
    ticks.textContent = String(count);
  }
});
document.body.dataset["ready"] = "true";
