/** English page titles of the route table (`routes.*`, UXB-P11); same keys as `routes.de.ts`. */
import { kitState } from "./kit";

export const routesEn = {
  routes: {
    app: "App",
    appNamed: "{name}",
    builder: "Edit app",
    builderNamed: "Edit {name}",
    review: "Review",
    runner: "App",
    task: "Task",
    styleguide: "Style guide",
    notFound: kitState("en", "not_found.title"),
  },
};
