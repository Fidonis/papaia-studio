/**
 * Files of the `form-approval` starter template (repository `templates/form-approval`), bundled
 * as text into their own chunk. Loaded only when a person starts an app from
 * this template, so the catalog and runner never download template code.
 */
const files: Readonly<Record<string, string>> = import.meta.glob("../../../../../../templates/form-approval/**", {
  query: "?raw",
  import: "default",
  eager: true,
});

export default files;
