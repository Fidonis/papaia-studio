/**
 * Files of the `calculator` starter template (repository `templates/calculator`), bundled
 * as text into their own chunk. Loaded only when a person starts an app from
 * this template, so the catalog and runner never download template code.
 */
const files: Readonly<Record<string, string>> = import.meta.glob("../../../../../../templates/calculator/**", {
  query: "?raw",
  import: "default",
  eager: true,
});

export default files;
