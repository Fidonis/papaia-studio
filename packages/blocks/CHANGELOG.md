# Changelog of the block runtime

Changes of `@papaia-studio/blocks` that an app notices when its owners bring the current runtime into it
(ADR-0119). The console shows the lines of every version newer than the app's runtime, and those under
"Unreleased". One plain line per change, no formatting; `templates/scripts/block_runtime.py` copies them into
`papaia_studio_core/vetted/block-runtime-history.json`.

## [Unreleased]

- File columns in tables show the file's name and open, download or replace it, instead of the bare word "file".
- A full storage budget of the app is named in plain words when an entry or a file cannot be saved.
- Table downloads contain what the table shows, and the download asks for the format.
- Key figures can be shown without a rating.
- Acceptance routes are checked in the order they are written.
- Voice notes can be matched to the entries of a list, and entries can be saved as import files for other systems.
- Orders handed to papaia Flow show the state of their step, with a plain message when a step was not handed over.
- Rows above the writer's clearance are no longer offered for writing.
- Voice input and help for apps on a shared terminal.
- Charts can show a planned value next to the actual one, with the deviation in the table.
- Smaller fixes from the usability review of building, submitting and sharing.

## [0.3.0] - 2026-12-29

- First runtime with a change list of its own; earlier changes are in the project changelog.
