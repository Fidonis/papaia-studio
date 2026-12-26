/**
 * Living style guide (development builds only, route `/styleguide`).
 *
 * Shows every component of the design system with realistic governance
 * examples, in the current theme and locale, so that changes can be reviewed
 * visually and checked with axe (test/styleguide.test.tsx renders this page).
 * The sample content is fixed English text on purpose: it is a developer
 * tool, not part of the product, and production builds do not contain it.
 */
import { type ReactNode, useMemo, useState } from "react";

import { DATA_CLASSES, type FileDiff, RISK_TIERS } from "../../api/types";
import { useI18n } from "../../i18n";
import { usePageTokens } from "../../lib/pageTokens";
import { Avatar } from "../Avatar";
import { Button, IconButton } from "../Button";
import { Card, DescriptionList, Grid } from "../Card";
import { BarList, Donut, Sparkline } from "../Charts";
import { CodeBlock } from "../CodeBlock";
import { Combobox } from "../Combobox";
import { ConfirmDialog, Dialog, Drawer } from "../Dialog";
import { DiffView } from "../DiffView";
import { DropdownMenu } from "../DropdownMenu";
import { type Column, DataTable } from "../DataTable";
import { Alert, Badge, EmptyState, ErrorState, Loading, LoadingBlock, Skeleton } from "../Feedback";
import { Checkbox, FormActions, FormGrid, FormSection, RadioGroup, SelectField, Switch, TextArea, TextField } from "../Form";
import { AppStatusBadge, DataClassBadge, LifecycleBadge, TierBadge } from "../Governance";
import { Icon } from "../Icon";
import { ICON_NODES, type IconName } from "../icons/lucide";
import { Kbd } from "../Kbd";
import { PageHeader } from "../PageHeader";
import { Pagination, TokenPagination } from "../Pagination";
import { Popover } from "../Popover";
import { Stat } from "../Stat";
import { Stepper } from "../Stepper";
import { Tabs } from "../Tabs";
import { Timeline } from "../Timeline";
import { useToast } from "../Toasts";
import { Tooltip } from "../Tooltip";

interface DemoApp {
  readonly id: string;
  readonly name: string;
  readonly owner: string;
  readonly tier: (typeof RISK_TIERS)[number];
  readonly users: number;
  readonly updated: string;
}

const APPS: readonly DemoApp[] = [
  { id: "a1", name: "Purchase requests", owner: "Max Muster", tier: "H", users: 112, updated: "2026-11-10T09:12:00Z" },
  { id: "a2", name: "Travel cost calculator", owner: "Erika Example", tier: "G", users: 48, updated: "2026-11-12T15:40:00Z" },
  { id: "a3", name: "Shift planner", owner: "Jonas Berger", tier: "K", users: 23, updated: "2026-10-30T07:05:00Z" },
  { id: "a4", name: "Supplier contacts", owner: "Lea Wagner", tier: "T", users: 31, updated: "2026-11-01T11:00:00Z" },
  { id: "a5", name: "Invoice search", owner: "Tom Becker", tier: "H", users: 76, updated: "2026-11-13T08:30:00Z" },
  { id: "a6", name: "Onboarding checklist", owner: "Anna Schmid", tier: "T", users: 19, updated: "2026-09-21T13:15:00Z" },
  { id: "a7", name: "Sales metrics dashboard", owner: "Max Muster", tier: "T", users: 64, updated: "2026-11-11T10:45:00Z" },
];

const DIFF: readonly FileDiff[] = [
  {
    path: "papaia-studio.yaml",
    status: "modified",
    binary: false,
    hunks: [
      {
        header: "@@ -12,6 +12,9 @@ spec:",
        lines: [
          { op: " ", text: "  permissions:" },
          { op: " ", text: "    - kind: store" },
          { op: "-", text: "      tables: [requests]" },
          { op: "+", text: "      tables: [requests, approvals]" },
          { op: "+", text: "    - kind: export" },
          { op: "+", text: "      formats: [xlsx]" },
        ],
      },
    ],
  },
];

const MANIFEST = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests
  name: Purchase requests
spec:
  visibility: { reach: team, groups: [purchasing] }
  permissions:
    - kind: view
      view: open-orders`;

function Section({ id, title, children }: { readonly id: string; readonly title: string; readonly children: ReactNode }): ReactNode {
  return (
    <section id={id} className="styleguide-section" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>{title}</h2>
      {children}
    </section>
  );
}

const SWATCHES = [
  "bg", "surface", "surface-raised", "text", "text-muted", "border", "primary", "primary-surface", "primary-text", "accent", "danger", "danger-surface",
  "warning-surface", "success-surface", "info-surface", "chart-a", "chart-b", "chart-c", "chart-d", "chart-e", "chart-f", "chart-g", "chart-h",
];

const SECTIONS: readonly [string, string][] = [
  ["tokens", "Tokens"], ["type", "Typography"], ["buttons", "Buttons"], ["icons", "Icons"], ["forms", "Forms"], ["status", "Status"],
  ["feedback", "Feedback"], ["cards", "Cards and metrics"], ["charts", "Charts"], ["table", "Data table"], ["navigation", "Navigation"],
  ["overlays", "Overlays"], ["flows", "Flows and history"], ["code", "Code"],
];

export function StyleguidePage(): ReactNode {
  const { number, relativeTime } = useI18n();
  const toast = useToast();
  const [text, setText] = useState("Purchase requests");
  const [area, setArea] = useState("");
  const [select, setSelect] = useState("team");
  const [combo, setCombo] = useState<string | null>("open-orders");
  const [check, setCheck] = useState(true);
  const [toggle, setToggle] = useState(false);
  const [radio, setRadio] = useState("team");
  const [tab, setTab] = useState("overview");
  const [dialog, setDialog] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [page, setPage] = useState(3);
  const tokens = usePageTokens();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());

  const columns = useMemo<Column<DemoApp>[]>(
    () => [
      { id: "name", header: "App", rowHeader: true, cell: (r) => <a href={`#${r.id}`}>{r.name}</a>, sortValue: (r) => r.name, filterValue: (r) => `${r.name} ${r.owner}` },
      { id: "owner", header: "Owner", cell: (r) => (
        <span className="row">
          <Avatar name={r.owner} size="sm" decorative />
          {r.owner}
        </span>
      ), sortValue: (r) => r.owner },
      { id: "tier", header: "Risk tier", cell: (r) => <TierBadge tier={r.tier} />, sortValue: (r) => "GTHK".indexOf(r.tier) },
      { id: "users", header: "Users", numeric: true, align: "end", cell: (r) => number(r.users), sortValue: (r) => r.users },
      { id: "updated", header: "Updated", cell: (r) => relativeTime(r.updated), sortValue: (r) => r.updated, defaultHidden: false },
    ],
    [number, relativeTime],
  );

  return (
    <>
      <PageHeader
        title="Style guide"
        eyebrow="Design system"
        intro="Every component of the console in the current theme and language. Development builds only."
        breadcrumbs={[{ label: "Console", to: "/catalog" }, { label: "Style guide" }]}
      />
      <nav aria-label="Style guide sections" className="styleguide-toc">
        {SECTIONS.map(([id, label]) => (
          <a key={id} href={`#${id}`}>
            {label}
          </a>
        ))}
      </nav>

      <Section id="tokens" title="Colour tokens">
        <ul className="styleguide-swatches">
          {SWATCHES.map((name) => (
            <li key={name} className="styleguide-swatch">
              <div className="styleguide-swatch__chip" style={{ ["--swatch" as string]: `var(--color-${name})` }} />
              <div className="styleguide-swatch__name">--color-{name}</div>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="type" title="Typography">
        <p className="page-header__eyebrow">Eyebrow</p>
        <h1>Heading 1 – Purchase requests</h1>
        <h2>Heading 2 – Data access</h2>
        <h3>Heading 3 – Permissions</h3>
        <p>
          Body text in IBM Plex Sans, headings in Manrope. Apps reach company data only through the gateway; <strong>every permission is enforced</strong>,
          never only declared. Inline <code>{"tool:erp/get_order:read"}</code> and <Kbd>Ctrl K</Kbd>.
        </p>
        <p className="meta">Muted meta text, e.g. “updated 3 hours ago”.</p>
      </Section>

      <Section id="buttons" title="Buttons">
        <div className="btn-row">
          <Button variant="primary" icon="rocket">Submit for approval</Button>
          <Button>Secondary</Button>
          <Button variant="ghost" icon="filter">Ghost</Button>
          <Button variant="danger" icon="power">Switch off app</Button>
          <Button variant="link">Link button</Button>
          <Button busy>Saving</Button>
          <Button disabled>Disabled</Button>
        </div>
        <div className="btn-row">
          <Button size="sm">Small</Button>
          <Button size="lg" variant="primary">Large</Button>
          <IconButton icon="pencil" label="Edit" />
          <IconButton icon="trash-2" label="Delete" variant="secondary" />
          <IconButton icon="refresh-cw" label="Refresh" size="sm" />
        </div>
      </Section>

      <Section id="icons" title="Icons">
        <ul className="row" aria-label="Vendored icons">
          {(Object.keys(ICON_NODES) as IconName[]).map((name) => (
            <li key={name} className="row" style={{ listStyle: "none" }}>
              <Tooltip content={name}>
                <button type="button" className="btn btn--ghost btn--icon" aria-label={name}>
                  <Icon name={name} />
                </button>
              </Tooltip>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="forms" title="Forms">
        <FormSection title="App details" description="Name and purpose appear in the catalog and in the data sheet.">
          <FormGrid>
            <TextField label="Name" value={text} onChange={setText} required hint="Shown in the catalog." />
            <TextField label="Slug" value="purchase-requests" onChange={() => undefined} error="This slug is already taken." />
          </FormGrid>
          <TextArea label="Purpose" value={area} onChange={setArea} maxLength={200} showCount placeholder="Why does this app process data?" />
          <SelectField
            label="Reach"
            value={select}
            onChange={setSelect}
            options={[
              { value: "private", label: "Private" },
              { value: "team", label: "Team" },
              { value: "org", label: "Whole organisation" },
            ]}
          />
          <Combobox
            label="Data view"
            value={combo}
            onChange={setCombo}
            hint="Type to search."
            options={[
              { value: "open-orders", label: "Open orders", description: "Internal · ERP" },
              { value: "suppliers", label: "Suppliers", description: "Partner contact data" },
              { value: "headcount", label: "Headcount by department", description: "Employee data, aggregated (k ≥ 5)" },
            ]}
          />
        </FormSection>
        <FormSection title="Visibility" description="Who can open the app.">
          <RadioGroup
            label="Audience"
            variant="cards"
            value={radio}
            onChange={setRadio}
            options={[
              { value: "private", label: "Only me", description: "No review needed." },
              { value: "team", label: "My team", description: "Review by a team reviewer." },
              { value: "org", label: "Organisation", description: "Review by the data owner." },
            ]}
          />
          <Checkbox label="Notify my team when it is published" checked={check} onChange={setCheck} description="One message in the team channel." />
          <Switch label="Maintenance notice" checked={toggle} onChange={setToggle} description="Applies immediately." />
          <FormActions>
            <Button>Cancel</Button>
            <Button variant="primary">Save</Button>
          </FormActions>
        </FormSection>
      </Section>

      <Section id="status" title="Status and classification">
        <div className="btn-row">
          {RISK_TIERS.map((t) => (
            <TierBadge key={t} tier={t} />
          ))}
        </div>
        <div className="btn-row">
          {DATA_CLASSES.map((c) => (
            <DataClassBadge key={c} value={c} />
          ))}
        </div>
        <div className="btn-row">
          <AppStatusBadge status="private" />
          <AppStatusBadge status="testgroup" />
          <AppStatusBadge status="post_review_pending" />
          <AppStatusBadge status="reviewed" />
          <AppStatusBadge status="self_approved" />
          <AppStatusBadge status="no_approval_needed" />
          <AppStatusBadge status="rejected" />
          <LifecycleBadge state="in_review" />
          <LifecycleBadge state="frozen" />
          <LifecycleBadge state="killed" />
          <Badge tone="primary">New</Badge>
        </div>
      </Section>

      <Section id="feedback" title="Feedback">
        <Alert tone="info" title="Review needed">
          <p>This version reads personal data. A data owner must approve it.</p>
        </Alert>
        <Alert tone="success" title="Published">
          <p>Version 7 is live for the purchasing team.</p>
        </Alert>
        <Alert tone="warning" title="Qualification expires soon" actions={<Button size="sm">Renew now</Button>}>
          <p>Your Q3 qualification expires in 12 days.</p>
        </Alert>
        <ErrorState error={new Error("demo")} onRetry={() => undefined} />
        <Loading />
        <LoadingBlock lines={2} />
        <Skeleton width="12rem" height="1rem" />
        <EmptyState title="No apps yet" illustration="apps" action={<Button variant="primary" icon="plus">New app</Button>}>
          Start from a template or describe your app to the builder.
        </EmptyState>
        <div className="btn-row">
          <Button onClick={() => { toast.show("Saved.", "success"); }}>Success toast</Button>
          <Button onClick={() => { toast.show("Connector unreachable.", "danger", { title: "Sync failed", action: { label: "Retry", onClick: () => undefined } }); }}>
            Error toast
          </Button>
        </div>
      </Section>

      <Section id="cards" title="Cards and metrics">
        <Grid min="13rem">
          <Stat label="Live apps" value={number(128)} icon="app-window" delta={0.08} deltaLabel="vs. last month" trend={[90, 96, 101, 108, 115, 121, 128]} />
          <Stat label="Open reviews" value={number(14)} icon="git-pull-request" delta={-0.12} goodDirection="down" deltaLabel="vs. last week" />
          <Stat label="Overdue reviews" value={number(3)} icon="clock" tone="warning" hint="SLA exceeded" />
          <Stat label="Active emergency stops" value={number(1)} icon="power" tone="danger" />
        </Grid>
        <Grid min="20rem">
          <Card title="Purchase requests" description="Owned by Purchasing" icon="app-window" actions={<IconButton icon="ellipsis" label="More actions" />}>
            <DescriptionList
              items={[
                { term: "Risk tier", value: <TierBadge tier="H" /> },
                { term: "Highest data class", value: <DataClassBadge value="personal" /> },
                { term: "Owner", value: "Max Muster" },
              ]}
            />
          </Card>
          <Card title="Danger zone" tone="danger" description="Actions that affect every user of this app." footer={<Button variant="danger" icon="power" onClick={() => { setConfirm(true); }}>Switch off</Button>} />
        </Grid>
      </Section>

      <Section id="charts" title="Charts">
        <Grid min="18rem">
          <Card title="Calls per day">
            <Sparkline label="Calls per day over two weeks" values={[12, 18, 15, 22, 30, 28, 35, 31, 40, 38, 44, 41, 47, 52]} width={260} height={56} />
          </Card>
          <Card title="Apps by risk tier">
            <Donut label="Apps by risk tier" centerLabel="apps" data={[{ label: "G", value: 58 }, { label: "T", value: 41 }, { label: "H", value: 22 }, { label: "K", value: 7 }]} />
          </Card>
          <Card title="Denied calls by reason">
            <BarList label="Denied calls by reason" data={[{ label: "Not approved", value: 41 }, { label: "User lacks right", value: 27 }, { label: "Rate limited", value: 9 }, { label: "Switched off", value: 3 }]} />
          </Card>
        </Grid>
      </Section>

      <Section id="table" title="Data table">
        <DataTable
          caption="Apps"
          columns={columns}
          rows={APPS}
          getRowId={(r) => r.id}
          getRowLabel={(r) => r.name}
          filterable
          selectable
          selected={selected}
          onSelectedChange={setSelected}
          bulkActions={() => <Button size="sm" variant="danger" icon="power">Switch off</Button>}
          pageSize={5}
          defaultSort={{ column: "users", direction: "desc" }}
          storageKey="styleguide"
        />
        <DataTable caption="Loading example" columns={columns} rows={undefined} getRowId={(r) => r.id} loading />
        <DataTable caption="Empty example" columns={columns} rows={[]} getRowId={(r) => r.id} emptyTitle="No apps match" emptyText="Apps you own appear here." />
      </Section>

      <Section id="navigation" title="Navigation">
        <Tabs
          label="App sections"
          selected={tab}
          onSelect={setTab}
          items={[
            { id: "overview", label: "Overview", icon: "layout-grid", content: <p>Overview panel.</p> },
            { id: "access", label: "Data access", icon: "database", count: 4, content: <p>Data access panel.</p> },
            { id: "history", label: "History", icon: "history", content: <p>History panel.</p> },
          ]}
        />
        <Tabs
          label="Period"
          variant="segmented"
          selected="7d"
          onSelect={() => undefined}
          items={[
            { id: "24h", label: "24 h", content: null },
            { id: "7d", label: "7 days", content: <p className="meta">Last 7 days.</p> },
            { id: "30d", label: "30 days", content: null },
          ]}
        />
        <Pagination page={page} pages={12} onPage={setPage} label="Numbered pages example" />
        <TokenPagination label="Page token example" page={tokens.page} hasPrevious={tokens.hasPrevious} hasNext onPrevious={tokens.previous} onNext={() => { tokens.next(`t${String(tokens.page)}`); }} />
      </Section>

      <Section id="overlays" title="Overlays">
        <div className="btn-row">
          <Button onClick={() => { setDialog(true); }}>Open dialog</Button>
          <Button onClick={() => { setDrawer(true); }}>Open drawer</Button>
          <Button variant="danger" icon="power" onClick={() => { setConfirm(true); }}>Emergency stop</Button>
          <Tooltip content="Only the data owner can approve personal data.">
            <Button variant="ghost" icon="circle-help">Why?</Button>
          </Tooltip>
          <Popover label="Filters" trigger={(p) => <Button {...p} icon="list-filter">Filters</Button>}>
            {(close) => (
              <>
                <Checkbox label="Only my apps" checked={check} onChange={setCheck} />
                <Button size="sm" variant="primary" onClick={close}>Apply</Button>
              </>
            )}
          </Popover>
          <DropdownMenu
            label="App actions"
            triggerText="Actions"
            triggerIcon="ellipsis"
            triggerVariant="secondary"
            items={[
              { id: "open", label: "Open app", icon: "external-link" },
              { id: "versions", label: "Versions", icon: "history", shortcut: "V" },
              { type: "separator", id: "s1" },
              { id: "kill", label: "Switch off", icon: "power", danger: true },
            ]}
          />
        </div>
        <Dialog open={dialog} title="Report a problem" description="The app owner receives your report." onClose={() => { setDialog(false); }} footer={<Button variant="primary">Send</Button>}>
          <TextArea label="What happened?" value={area} onChange={setArea} />
        </Dialog>
        <Drawer open={drawer} title="Purchase requests" description="Release 7 · reviewed" onClose={() => { setDrawer(false); }}>
          <DescriptionList items={[{ term: "Owner", value: "Max Muster" }, { term: "Risk tier", value: <TierBadge tier="H" /> }]} />
        </Drawer>
        <ConfirmDialog
          open={confirm}
          title="Switch off “Purchase requests”?"
          description="All 112 users lose access within two seconds. It must be confirmed within 48 hours."
          confirmLabel="Switch off now"
          confirmPhrase="purchase-requests"
          onConfirm={() => { setConfirm(false); }}
          onCancel={() => { setConfirm(false); }}
        />
      </Section>

      <Section id="flows" title="Flows and history">
        <Stepper
          label="Publish request"
          current={2}
          steps={[
            { id: "check", label: "Checks", description: "No blocking findings" },
            { id: "diff", label: "Capability diff", description: "2 new permissions" },
            { id: "review", label: "Review", description: "Data owner" },
            { id: "release", label: "Release" },
          ]}
        />
        <Timeline
          label="Governance trail"
          items={[
            { id: "1", title: "Version 7 released", at: "2026-11-13T09:00:00Z", actor: "Max Muster", icon: "rocket", tone: "success" },
            { id: "2", title: "Review approved by data owner", at: "2026-11-12T16:20:00Z", actor: "Lea Wagner", icon: "badge-check", tone: "info" },
            { id: "3", title: "Export permission added", at: "2026-11-11T10:00:00Z", actor: "Max Muster", icon: "file-pen-line", description: <TierBadge tier="H" /> },
            { id: "4", title: "Emergency stop triggered", at: "2026-10-02T07:45:00Z", actor: "Security team", icon: "power", tone: "danger" },
          ]}
        />
        <div className="row">
          <Avatar name="Erika Example" />
          <Avatar name="Max Muster" />
          <Avatar name="Lea Wagner" size="lg" />
          <Avatar name="tom.becker" size="sm" />
        </div>
      </Section>

      <Section id="code" title="Code">
        <CodeBlock title="papaia-studio.yaml" code={MANIFEST} lineNumbers />
        <DiffView files={DIFF} />
      </Section>
    </>
  );
}
