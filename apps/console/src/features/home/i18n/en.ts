/** English texts of the overview, Studio's start page (`home.*`, S-25, S-28 Nr. 1). */
import type { Widen } from "../../../i18n";
import type { homeDe } from "./de";

export const homeEn: Widen<typeof homeDe> = {
  title: "Overview",
  intro: "Your tasks, your apps and what is new for you.",
  unavailable: "This cannot be loaded right now.",
  retry: "Try again",
  tasks: { title: "My tasks", all: "All tasks", none: "Nothing is waiting for you right now.", noneReached: "No tasks from the modules that answered.", onlyNew: { one: "{count} open: a new app, see “New for me”.", other: "{count} open, all of them new apps: see “New for me”." } },
  apps: { title: "My apps", all: "Go to the catalog", none: "Apps you open or mark with a star appear here." },
  new: { title: "New for me", catalog: "New or changed in the catalog:", none: "In the last 14 days nothing was added that you have not opened yet." },
  build: {
    title: "Build your own apps",
    noRight: "You may not build apps in Studio yet; ask the administration for the build right with “Request build right”.",
  },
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
  },
};
