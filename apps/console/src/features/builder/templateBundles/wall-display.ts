/**
 * Files of the `wall-display` starter template (repository `templates/wall-display`), bundled
 * as text into their own chunk. Loaded only when a person starts an app from
 * this template, so the catalog and runner never download template code.
 */
const files: Readonly<Record<string, string>> = import.meta.glob("../../../../../../templates/wall-display/**", {
  query: "?raw",
  import: "default",
  eager: true,
});

export default files;
