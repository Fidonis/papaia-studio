---
status: accepted
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: ADR-0024 (console design system), ADR-0058 (block apps), ADR-0059 (console look), WCAG 2.2 AA, BITV 2.0
informed: console and block runtime maintainers
---

# Accessible builder canvas and form errors

## Context and problem statement

An accessibility review of the console (axe on 40 screens in light and dark mode, keyboard and
screen-reader walkthroughs) found no blockers but six major problems, most of them in the simple
builder:

* The canvas named blocks by their internal id and English type ("Block report-form (form)"), and
  the selected block was marked only by a CSS class.
* About eighteen sample controls of the preview were live tab stops between the outline and the
  inspector.
* Switching between simple and code mode lost focus to `<body>`.
* On phones the canvas was moved to the top with CSS `order`, while the tab order still started
  with the palette.
* Blocks could be moved to another page only by dragging.
* Submitting a form with errors left focus on the button, and nothing was announced.

## Decision

### Canvas (block runtime, editor mode)

* `EditorOptions.name(blockId)` gives the frame its accessible name; the console passes the name
  the outline uses ("Form: New report"). Without it the runtime uses the block's kind in the
  runtime's language, never the id.
* The selected frame has `aria-current="true"`.
* Block bodies are `inert` in editor mode: the canvas is **one** tab stop (roving `tabindex`), and
  the arrow keys, Home and End move between frames. Clicks still reach the frame and select the
  block. `EditorOptions.interactive` lifts `inert`; the console's **Try out** toggle sets it.
* The app's screen title is an h3 below the canvas's "Preview" h2 (`CANVAS_HEADING_OFFSET` 3).
* The runtime's dark colours apply when the operating system is dark and the host page did not
  choose light, or when the host page chose dark (`<html data-theme>`), so the canvas follows the
  console's theme choice. Apps in the sandboxed runner frame still follow the operating system.

### Builder workspace

* A change of `?mode=` counts as a new page for the shell's route focus, so focus goes to the page
  heading after switching between simple and code mode.
* On phones the columns keep DOM order; a "Go to the preview" link at the top jumps to the canvas.
* Each outline block has a "Move to another page" menu (WCAG 2.5.7).
* Undo and redo announce the step ("Undone: Table moved") and carry `aria-keyshortcuts`.
* Block names are cut only at a word ("…"), and outline names and sidebar labels wrap instead of
  being cut off with an ellipsis.

### Forms: error summary

`ErrorSummary` (components/Form.tsx) lists a form's errors with links to the fields. On a failed
submit it gets focus (`role="alert"`, `tabindex="-1"`), so screen readers hear the errors and
keyboard users land on them. Each link focuses its field. The inline errors stay.

### Console-wide

* Meaningful text is at least 12 px (`--text-2xs` is 12 px).
* Accessible names start with the visible text (brand link, account button, data-flow cells).
* Page-header actions, segmented tabs, filter fields and selects shrink or wrap at 320 px.

## Consequences

* Good: keyboard and screen-reader users can build an app with the same steps as mouse users.
* Good: the runtime change is backwards compatible; without `name` and `interactive` the canvas
  behaves as before apart from `inert`.
* Neutral: trying out the preview is one extra click; the note under the canvas says so.
* Bad: `inert` needs current browsers (all supported ones have it).

## Confirmation

* `packages/blocks/test/render.test.ts`: names, `aria-current`, one tab stop, inert bodies, arrow
  keys, Home and End, interactive mode.
* `apps/console/test/features/simpleBuilder.test.tsx`: names in the canvas, try out, mode switch
  focus, DOM order on phones, move to another page, undo announcement.
* `apps/console/test/a11yStyles.test.ts`: 12 px minimum, reflow rules, no truncated names.
* `apps/console/test/components/errorSummary.test.tsx`: focus, links, axe.
* `tests/e2e/console/console-a11y.spec.ts` (e2e workflow, no Compose stack): the production build
  with a fixed API, axe in light and dark mode, 320 px reflow and error-summary focus in desktop
  and phone Chromium.
