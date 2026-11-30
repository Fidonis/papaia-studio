/**
 * German page titles of the route table (`routes.*`, UXB-P11) that no page
 * catalog has yet: generic titles of pages that name an object, and the
 * titles with the object's name the gateway shows when the person may read it.
 * Merged into the shared catalog with `extend`.
 */
import { kitState } from "./kit";

export const routesDe = {
  routes: {
    app: "App",
    appNamed: "{name}",
    builder: "App bearbeiten",
    builderNamed: "{name} bearbeiten",
    review: "Prüfung",
    runner: "App",
    task: "Aufgabe",
    styleguide: "Gestaltungsleitfaden",
    // The kit's fixed text of the state page (pattern 8): the frame and the page say the same.
    notFound: kitState("de", "not_found.title"),
  },
};
