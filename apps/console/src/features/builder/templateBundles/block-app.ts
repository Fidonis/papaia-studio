/**
 * Files of the `block-app` starter (repository `templates/block-app`, ADR-0058):
 * the boot page, the vendored block runtime, SDK and vetted libraries, and the
 * manifest. Bundled as text into their own chunk, loaded only when a person
 * creates a block app. The vendored files are generated before the build
 * (`npm run vendor -w @papaia-studio/templates`, run by the console's
 * `prebuild`); `simple/bundle.ts` refuses an incomplete set.
 */
const files: Readonly<Record<string, string>> = import.meta.glob("../../../../../../templates/block-app/**", {
  query: "?raw",
  import: "default",
  eager: true,
});

export default files;
