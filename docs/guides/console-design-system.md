# Console design system

This guide is for people who build screens in the papaia Studio console. It covers
the design tokens, the components in `apps/console/src/components/`, the
application shell, and the rules every screen must follow. The decision record
is [ADR-0024](../adr/0024-console-design-system-and-shell.md); the look of the
Fidonis website and tenant branding are
[ADR-0059](../adr/0059-console-look-and-tenant-branding.md).

Run the console in development mode and open **`/styleguide`** to see every
component in the current appearance and language. The style guide is not part of
production builds.

## Principles

- **Calm and dense.** 14 px base text in IBM Plex Sans, generous line height,
  a white page with warm paper panels, one primary action per view. Colour
  signals state, never decoration.
- **Like the website.** Manrope 800 display headings, small mono eyebrows and
  tags, gold calls to action with a trailing arrow, icons in small tiles. No
  sparkle icons and no chat-composer layouts.
- **Accessible by construction.** WCAG 2.2 AA: every control has a visible
  label, every state is stated in text (not only colour), focus is always
  visible, everything works with the keyboard, targets are at least 24 px.
- **Explain, never decide.** Governance values (risk tier, data class, check
  results, reviewers) are computed on the server. Components only present them.
- **Self-contained.** No CDN, no third-party request: fonts and icons are
  vendored, the CSP stays at `'self'`.

## Tokens

All tokens live in `src/styles/tokens.css`. Use semantic roles, never raw hex
values. Every colour, radius, font, font size, spacing and shadow token takes
its value from a variable of the kit (`--pk-*`, from the kit stylesheet the
console loads first), directly, through `color-mix(in srgb, …)` or `calc`.
The console never gives a kit variable a value and no console stylesheet
writes a colour literal, a font name or a literal radius:
`test/kitStatic.test.ts` (the kit static check, PLT-24-A2) fails otherwise.
What stays the console's own is layout: control sizes, the builder's widths,
motion curves and layers.

| Group | Examples | Notes |
|---|---|---|
| Surfaces | `--color-bg`, `--color-surface`, `--color-surface-raised`, `--color-surface-hover` | Page background, subtle fills, cards and inputs, hover |
| Text | `--color-text`, `--color-text-muted`, `--color-text-inverse` | Muted text still meets 4.5:1 on every surface |
| Lines | `--color-border` (inputs, 3:1), `--color-border-subtle` (dividers), `--color-border-strong` | Input boundaries must use `--color-border` |
| Accent | `--color-primary`, `--color-primary-hover`, `--color-on-primary`, `--color-primary-surface`, `--color-primary-text`, `--color-focus` | The kit's primary fill and its secondary for text; the highlight is the kit's gold (warning hue), blue under `data-accent="blue"`; a custom colour is set at run time by `lib/branding.tsx` (standalone only) |
| Status | `--color-{info,success,warning}-text/-surface`, `--color-danger`, `--color-danger-surface`, `--color-neutral-*` | Pair text and surface of the same status |
| Risk tiers | `--color-tier-{g,t,h,k}-text/-surface` | Spec §6.2 |
| Data classes | `--color-dc-{public,internal,partner,personal,employee,confidential,special,secret}-text/-surface` | A kit hue each (state or chart colour), mixed with the text colour and faint on the raised surface (spec §5.1) |
| Charts | `--color-chart-a` … `--color-chart-h`, `--color-chart-track` | The kit's series `--pk-chart-0` … `--pk-chart-6` and `--pk-chart-other`, fixed order, never cycled; text never uses series colours |
| Type | `--font-sans`, `--font-heading`, `--font-label`, `--font-mono`, `--text-2xs` … `--text-3xl`, `--weight-*`, `--leading-*`, `--tracking-label`, `--tracking-heading` | rem based, so browser zoom works |
| Space | `--space-0` … `--space-16` | 4 px grid |
| Shape | `--radius-xs` … `--radius-lg`, `--radius-full` | |
| Elevation | `--shadow-xs` … `--shadow-lg`, `--shadow-overlay` | |
| Motion | `--duration-fast/base/slow`, `--ease-standard/emphasized/exit` | Disabled under `prefers-reduced-motion` |
| Layers | `--z-sticky`, `--z-sidebar`, `--z-dropdown`, `--z-overlay`, `--z-toast` | |

**Appearance.** The appearance is the person's platform setting, which the
gateway's kit frame writes into the first byte as `<html data-theme>` (none:
the OS decides); the person changes it in My area or with the frame's footer
row, never in the console, and the console stores nothing in the browser
(PLT-28, ADR-0084). The kit switches its variables with the appearance, so
`tokens.css` has no separate light and dark sections: both are the kit's.
`prefers-contrast: more` strengthens borders and muted text with kit colours;
`forced-colors` falls back to system colours.

**Changing a colour.** Point the role at another kit variable (or mix two),
then run `npm run test --workspace @papaia-studio/console -- contrast kitStatic`.
`test/tokenValues.ts` resolves every role with the kit's light and dark
values; every text pair must reach 4.5:1, every boundary and focus indicator
3:1, in light and dark mode.

## Typography and fonts

The kit's pairing: IBM Plex Sans for text (`--font-sans` = `--pk-font-body`),
Manrope for headings and the brand (`--font-heading` = `--pk-font-brand`) and
IBM Plex Mono for labels and code (`--font-label`, `--font-mono` =
`--pk-font-mono`). The console ships no font of its own: the kit serves the
font files with its stylesheet under `/_kit/<version>/fonts/`, each with its
licence. The design check (`make design`) fails on text drawn in any other
font.

- Page titles: Manrope, `--tracking-heading`; start pages pass `hero` and
  may set one `highlight` word that shows in the accent colour.
- Eyebrows (`.eyebrow`, `PageHeader eyebrow`), sidebar group labels, card
  kickers (`.kicker`), table column labels and badges use `--font-label`:
  small, upper case, letter-spaced, muted.
- Icons next to a title sit in a small tile (`.icon-tile`, `.card__icon`).
- A primary call to action gets a trailing arrow: `<Button variant="primary" arrow>`.

## Icons

123 icons from Lucide (ISC licence, `src/components/icons/LICENSE.lucide`),
stored as data in `src/components/icons/lucide.ts`. To add one, put its name
into `ICONS` in `apps/console/scripts/vendor-icons.mjs` and regenerate from a
`lucide-static` package:

```sh
node apps/console/scripts/vendor-icons.mjs <path>/lucide-static/icon-nodes.json <version>
```

`<Icon name="shield" />` is decorative by default. A standalone icon needs
`label`, or use `IconButton`, which also shows the label as a tooltip.

## Interface elements

Import from `src/components/<Name>`. All user-facing text comes from the i18n
catalogs.

| Component | Use it for | Accessibility notes |
|---|---|---|
| `Button`, `LinkButton`, `IconButton` | Actions; variants `primary` (one per view), `secondary`, `ghost`, `danger`, `link`; sizes `sm`/`md`/`lg`; `icon`, `busy` | `type="button"` by default; busy keeps focus and sets `aria-busy`; `IconButton` requires `label` |
| `TextField`, `TextArea`, `SelectField`, `Combobox`, `Checkbox`, `Switch`, `RadioGroup`, `ChoiceGroup`, `Input` | Form input | Visible label, `hint` and `error` linked via `aria-describedby`, required stated in text; `Switch` only for settings that apply immediately |
| `FormSection`, `FormGrid`, `FormActions` | Form layout | Sections are labelled regions with their own heading |
| `DataTable` | Every list | Caption, `aria-sort`, sort buttons, labelled row checkboxes, polite result count; see below |
| `Pagination`, `TokenPagination` | Paging | Token paging has no page count by design |
| `Card`, `Grid`, `DescriptionList` | Grouping, details | `landmark` only where a region helps navigation |
| `Stat` | Metric tiles | Change stated in words ("down by 12 %"); colour follows whether the direction is good |
| `Sparkline`, `BarList`, `Donut` | Small charts | Hidden data table for screen readers, values as text, hover readout |
| `Badge`, `TierBadge` / `RiskTierPill`, `DataClassBadge` / `DataClassPill`, `AppStatusBadge`, `LifecycleBadge` | Status and classification | Text always present; sensitive classes carry an icon |
| `Alert` / `Callout` | Inline messages (info, success, warning, danger) | `live="assertive"` only for problems that need attention now |
| `useToast().show(message, tone, { title, action })` | Transient confirmations | Errors stay until dismissed; timers pause on hover and focus |
| `Loading`, `LoadingBlock`, `Skeleton`, `SkeletonText` | Loading states | Skeletons are decorative; a status text is announced |
| `EmptyState` | Empty lists and areas | With `title`: illustration and call to action |
| `ErrorState` | API errors | Plain-language message, support code, retry |
| `Tabs` | Sections of one page | APG keyboard pattern; `segmented` variant for view switches |
| `Dialog`, `Drawer`, `Sheet` | Modal tasks, side panels, mobile sheets | Native `<dialog>`: inert background, Escape, focus return |
| `ConfirmDialog` | Consequential actions | `confirmPhrase` requires typing, e.g. the app slug for an emergency stop |
| `Tooltip` | Supplementary hints | Hoverable, dismissible with Escape, never essential content |
| `Popover` | Small interactive panels | Focus moves in, Escape returns it |
| `DropdownMenu` | Action menus, column pickers, radio choices | Menu button pattern with typeahead |
| `CommandPalette` | Global jump and actions (Ctrl/Cmd+K) | Combobox in a modal dialog |
| `Breadcrumbs`, `PageHeader` | Page top | `PageHeader` sets `document.title`; breadcrumbs mark the current page |
| `Stepper` | Publish and review flows | `aria-current="step"`, status in text |
| `Timeline` | Governance trail, history | Ordered list with `<time>` |
| `CodeBlock`, `DiffView` | Manifests, policies, diffs | Copy button; diff lines labelled "added"/"removed" for screen readers |
| `Avatar`, `Kbd` | People, shortcuts | Initials only, never remote images |

### DataTable

```tsx
const columns: Column<App>[] = [
  { id: "name", header: t("…"), rowHeader: true, cell: (a) => <Link to={…}>{a.name}</Link>, sortValue: (a) => a.name },
  { id: "tier", header: t("…"), cell: (a) => <TierBadge tier={a.tier} />, sortValue: (a) => "GTHK".indexOf(a.tier) },
  { id: "users", header: t("…"), numeric: true, cell: (a) => number(a.users), sortValue: (a) => a.users },
];

<DataTable caption={t("…")} columns={columns} rows={data?.items} getRowId={(a) => a.id}
  loading={query.isLoading} error={query.error} onRetry={() => void query.refetch()}
  filterable storageKey="inventory" />
```

- **Client mode** (default): sorting by `sortValue`, quick filter over
  `filterValue` (or string sort values), `pageSize` for client paging.
- **Server mode**: pass `sort` + `onSortChange` and/or `filter` +
  `onFilterChange`; rows are shown as delivered. Paging with page tokens:

  ```tsx
  const pages = usePageTokens();
  const query = useQuery({ queryKey: ["apps", filter, pages.token], queryFn: () => api.apps({ page_token: pages.token }) });
  <DataTable … pagination={{ page: pages.page, hasPrevious: pages.hasPrevious,
    hasNext: query.data?.next_page_token != null, onPrevious: pages.previous,
    onNext: () => pages.next(query.data!.next_page_token!) }} />
  ```

  Call `pages.reset()` whenever filter or sort change: a token is only valid
  for the query that produced it.
- **Selection**: `selectable`, `selected`/`onSelectedChange`, `bulkActions`,
  `getRowLabel` for the checkbox names.
- Do not make whole rows keyboard targets; put a link in the row-header cell.

### Dangerous actions

Use `ConfirmDialog` with `tone="danger"`, a description of the impact (who
loses access, how fast, what the person who confirms must do) and, for emergency stops
and deletions, `confirmPhrase` set to the object's slug or name.

### Form errors

Validate on submit and show each error twice: inline at the field (`error` prop) and in an
`ErrorSummary` at the top of the form ([ADR-0064](../adr/0064-accessible-builder-canvas-and-form-errors.md)).
Give the fields a stable `id`, pass `errors` as `{ field, message }` in field order and increase
`attempt` on every failed submit; the summary then takes focus, is announced (`role="alert"`) and
each link focuses its field. When the inline message is generic ("Required."), prefix the summary
message with the field's label.

## Application shell

`src/layout/AppLayout.tsx` and `src/layout/navigation.ts`.

- **Navigation** in the frame is the gateway's
  (`services/gateway/src/papaia_studio_gateway/console_nav.py`, S-24 Nr. 3):
  "Übersicht" (kit), then "Apps" (Suchen, App-Katalog, Meine Apps, Neue App,
  Meine Aufgaben), "Prüfen" and "Verwaltung" (Not-Aus first, then Anbindungen
  freischalten, Werkzeugänderungen, Datenwege, Freigaben, Richtlinien, Freigabestufen, Einrichtung and
  the rows "Rollen vergeben" and "Audit-Log" into the manager, filtered on
  Studio). One rule per entry decides both whether the entry shows and
  whether the gateway serves its address; a person without the rule gets
  `403` with the kit's state "Nicht gefunden oder nicht erlaubt". People and
  roles are the manager's: `/admin/users` answers `308` to the manager's user
  page (`404` without a manager), and links to it load the document
  (`src/lib/documentLinks.ts`). `navigation.ts` stays the source of the
  command palette (grouped Apps, Build, Review, Learn, Administration,
  Compliance); its items list the roles that unlock them and an optional
  minimum qualification. Both only hide what a person cannot use; the
  control plane enforces every right again.
- **Adding a page.** Create `src/features/<area>/routes.tsx`:

  ```tsx
  import type { RouteObject } from "react-router";
  export const routes: RouteObject[] = [
    { path: "admin/data-paths", lazy: async () => ({ Component: (await import("./DataFlowsPage")).DataFlowsPage }) },
  ];
  ```

  It is mounted inside the shell automatically. If the path matches an item in
  `navigation.ts` (for example `/admin/data-paths`), the command palette
  shows it from then on; items without a page stay hidden. A page of the
  frame navigation also needs its row in `console_nav.py`, and every page
  its row in `ui/pages.yaml`. Paths follow S-25 (`/apps`, `/build/new`,
  `/build/{draft_id}`, `/run/{app_id}`, `/tasks`, `/admin/emergency-stop`,
  `/admin/integrations`, `/admin/data-paths`); an old path is never reused,
  the gateway answers it with `308` (`console_paths.py`). Paths reserved in
  the navigation: `/admin/overview`, `/admin/access`, `/admin/data-paths`,
  `/admin/security-events`, `/admin/settings`, `/build/new`, `/drafts`.
- **Page structure.** Start every page with `PageHeader` (title, optional
  `intro`, `breadcrumbs`, `actions`, `meta`). The shell moves focus to the
  page's `h1` after navigation and announces the document title.
- **Commands.** A page can add palette entries while mounted:
  `useRegisterCommands(useMemo(() => [{ id, label, group, icon, run }], deps))`.
- **Top bar.** Tenant (when the session names one), search / command palette,
  language and user menu (qualification, department, roles, sign out). The
  light/dark switch is a sidebar row (drawer row on small screens).
- **Branding.** The sidebar shows the tenant's logo, name and tagline from
  `GET /branding` (`BrandingProvider` in the shell; `useBranding()` elsewhere).
  Platform administrators set them under Settings, tab "Appearance". The logo
  is only ever an `<img>`; the accent colour reaches the page as
  `data-accent` or as custom properties set through the CSSOM.
- **Responsive.** Below 64 rem the sidebar becomes a modal drawer; on desktop
  it can collapse to icons (remembered per browser). The content area is
  limited to `--content-max` and uses 16 px gutters on phones.

## Internationalisation

Every string is a key in `src/i18n/de.ts` (source of keys) and `en.ts`; the
compiler and `test/i18n.test.ts` check completeness and placeholders. Plurals
use `{ one, other }` with `tp(key, count)`. Format with the translator, never
by hand: `date`, `dateTime`, `relativeTime`, `number`, `percent`, `compact`,
`list`.

## Testing

- Behaviour and keyboard tests for components: `apps/console/test/ui/`.
- axe: per component in those tests, and on the whole style guide in light and
  dark mode (`test/ui/shell.test.tsx`). jsdom cannot render, so colour
  contrast is checked on the tokens (`test/contrast.test.ts`).
- Lint: `eslint-plugin-jsx-a11y` (strict) is an error, not a warning. Disable a
  rule only on one line, with a comment that explains why the pattern is
  accessible (for example `aria-activedescendant` options).

## Checklist for a new screen

1. `PageHeader` with a unique title; breadcrumbs for nested pages.
2. Lists use `DataTable` with a caption; empty, loading and error states are
   meaningful.
3. One primary button; destructive actions use `ConfirmDialog`.
4. Every string in both catalogs; dates and numbers through the translator.
5. Works at 320 px width, at 200 % zoom, with keyboard only and in dark mode.
6. A test with `axe` for the new screen.
7. Accessible names start with the visible text; meaningful text is at least 12 px
   (`--text-2xs`); nothing meaningful is cut off with an ellipsis.
