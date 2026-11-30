/**
 * Files of the `document-search` starter template (repository `templates/document-search`), bundled
 * as text into their own chunk. Loaded only when a person starts an app from
 * this template, so the catalog and runner never download template code.
 */
const files: Readonly<Record<string, string>> = import.meta.glob("../../../../../../templates/document-search/**", {
  query: "?raw",
  import: "default",
  eager: true,
});

export default files;
