/** English texts of the overview, Studio's start page (`home.*`, S-25, S-28 Nr. 1). */
import type { Widen } from "../../../i18n";
import type { homeDe } from "./de";

export const homeEn: Widen<typeof homeDe> = {
  title: "Overview",
  intro: "Find apps that are shared with you, and build small apps of your own for your team.",
  welcome: {
    title: "Welcome to Studio",
    body: "The tour shows you in a few steps where to find apps and how to build one yourself. You can stop it at any time.",
    start: "Start the tour",
    skip: "Skip",
  },
  first: {
    title: "Your first app",
    intro: "Three steps to an app your team can use:",
    template: { title: "Choose a template", body: "Start from a ready-made app, for example a list of receipts." },
    column: { title: "Add a column", body: "Add what your team wants to record." },
    share: { title: "Share and submit", body: "Choose your group. A second person checks the app before others use it." },
    noRight: "You may not build apps in Studio yet; ask the administration for the build right with “Request build right”.",
  },
};
