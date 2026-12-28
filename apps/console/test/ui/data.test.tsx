/** DataTable, pagination, page tokens, charts, KPI tiles, timeline, code, diff. */
import { act, renderHook, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { BarList, Donut, Sparkline } from "../../src/components/Charts";
import { CodeBlock } from "../../src/components/CodeBlock";
import { type Column, DataTable } from "../../src/components/DataTable";
import { DiffView, diffStats } from "../../src/components/DiffView";
import { pageWindow, TokenPagination } from "../../src/components/Pagination";
import { Stat } from "../../src/components/Stat";
import { Stepper } from "../../src/components/Stepper";
import { Timeline } from "../../src/components/Timeline";
import { usePageTokens } from "../../src/lib/pageTokens";
import { axe } from "../utils";
import { mount } from "./helpers";

interface Row {
  readonly id: string;
  readonly name: string;
  readonly users: number;
}
const ROWS: Row[] = [
  { id: "1", name: "Purchase requests", users: 112 },
  { id: "2", name: "Travel costs", users: 48 },
  { id: "3", name: "Shift planner", users: 23 },
  { id: "4", name: "Invoice search", users: 76 },
];
const COLUMNS: Column<Row>[] = [
  { id: "name", header: "App", rowHeader: true, cell: (r) => r.name, sortValue: (r) => r.name },
  { id: "users", header: "Users", numeric: true, cell: (r) => String(r.users), sortValue: (r) => r.users },
];

const names = (): string[] => screen.getAllByRole("rowheader").map((c) => c.textContent);

describe("DataTable", () => {
  it("sorts by column with aria-sort and cycles asc → desc → none", async () => {
    const { container } = mount(<DataTable caption="Apps" columns={COLUMNS} rows={ROWS} getRowId={(r) => r.id} />);
    const header = await screen.findByRole("columnheader", { name: /Users/u });
    const button = within(header).getByRole("button");
    await userEvent.click(button);
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(names()).toEqual(["Shift planner", "Travel costs", "Invoice search", "Purchase requests"]);
    await userEvent.click(button);
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(names()[0]).toBe("Purchase requests");
    await userEvent.click(button);
    expect(header).not.toHaveAttribute("aria-sort");
    expect(screen.getByRole("table", { name: "Apps" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("4 entries");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("filters, shows a no-match state and clears the filter", async () => {
    mount(<DataTable caption="Apps" columns={COLUMNS} rows={ROWS} getRowId={(r) => r.id} filterable />);
    const filter = await screen.findByRole("searchbox", { name: "Filter Apps" });
    await userEvent.type(filter, "travel");
    expect(names()).toEqual(["Travel costs"]);
    await userEvent.clear(filter);
    await userEvent.type(filter, "nothing");
    expect(screen.getByText("No matches")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    expect(names()).toHaveLength(4);
  });

  it("selects rows, offers bulk actions and supports select-all with a mixed state", async () => {
    const bulk = vi.fn();
    mount(
      <DataTable
        caption="Apps"
        columns={COLUMNS}
        rows={ROWS}
        getRowId={(r) => r.id}
        getRowLabel={(r) => r.name}
        selectable
        bulkActions={(sel) => <button type="button" onClick={() => { bulk([...sel]); }}>Switch off</button>}
      />,
    );
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Travel costs" }));
    const all = screen.getByRole("checkbox", { name: "Select all rows on this page" });
    expect(all).toHaveAttribute("aria-checked", "mixed");
    expect(screen.getByRole("group", { name: "Actions for the selection" })).toHaveTextContent("1 selected");
    await userEvent.click(screen.getByRole("button", { name: "Switch off" }));
    expect(bulk).toHaveBeenCalledWith(["2"]);
    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    expect(screen.getByText("4 selected")).toBeInTheDocument();
  });

  it("hides columns from the column menu and remembers it", async () => {
    const { unmount } = mount(<DataTable caption="Apps" columns={COLUMNS} rows={ROWS} getRowId={(r) => r.id} storageKey="t1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Columns" }));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "Users" }));
    expect(screen.queryByRole("columnheader", { name: /Users/u })).toBeNull();
    unmount();
    mount(<DataTable caption="Apps" columns={COLUMNS} rows={ROWS} getRowId={(r) => r.id} storageKey="t1" />);
    expect(await screen.findByRole("columnheader", { name: /App/u })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Users/u })).toBeNull();
  });

  it("paginates on the client", async () => {
    mount(<DataTable caption="Apps" columns={COLUMNS} rows={ROWS} getRowId={(r) => r.id} pageSize={3} />);
    expect(await screen.findAllByRole("rowheader")).toHaveLength(3);
    await userEvent.click(screen.getByRole("button", { name: "Page 2" }));
    expect(names()).toEqual(["Invoice search"]);
    expect(screen.getByRole("button", { name: "Page 2" })).toHaveAttribute("aria-current", "page");
  });

  it("renders loading, error and empty states", async () => {
    const { rerender } = mount(<DataTable caption="Apps" columns={COLUMNS} rows={undefined} getRowId={(r) => r.id} loading />);
    expect(await screen.findByRole("table")).toHaveAttribute("aria-busy", "true");
    rerender(<p>x</p>);
    mount(<DataTable caption="Empty" columns={COLUMNS} rows={[]} getRowId={(r) => r.id} emptyTitle="No apps yet" emptyText="Create one." />);
    expect(await screen.findByText("No apps yet")).toBeInTheDocument();
    const retry = vi.fn();
    mount(<DataTable caption="Broken" columns={COLUMNS} rows={undefined} getRowId={(r) => r.id} error={new Error("x")} onRetry={retry} />);
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });

  it("delegates sorting to the server when controlled", async () => {
    const onSort = vi.fn();
    mount(<DataTable caption="Apps" columns={COLUMNS} rows={ROWS} getRowId={(r) => r.id} sort={null} onSortChange={onSort} />);
    await userEvent.click(within(await screen.findByRole("columnheader", { name: /Users/u })).getByRole("button"));
    expect(onSort).toHaveBeenCalledWith({ column: "users", direction: "asc" });
    // Server order is kept.
    expect(names()[0]).toBe("Purchase requests");
  });
});

describe("pagination", () => {
  it("computes a compact page window", () => {
    expect(pageWindow(1, 1)).toEqual([1]);
    expect(pageWindow(5, 10)).toEqual([1, null, 4, 5, 6, null, 10]);
    expect(pageWindow(2, 4)).toEqual([1, 2, 3, 4]);
  });

  it("keeps a stack of page tokens", () => {
    const { result } = renderHook(() => usePageTokens());
    expect(result.current.token).toBeUndefined();
    act(() => { result.current.next("t2"); });
    act(() => { result.current.next("t3"); });
    expect(result.current).toMatchObject({ token: "t3", page: 3, hasPrevious: true });
    act(() => { result.current.previous(); });
    expect(result.current.token).toBe("t2");
    act(() => { result.current.reset(); });
    expect(result.current).toMatchObject({ token: undefined, page: 1, hasPrevious: false });
  });

  it("renders token pagination without a page count", async () => {
    const onNext = vi.fn();
    mount(<TokenPagination page={2} hasPrevious hasNext={false} onPrevious={() => undefined} onNext={onNext} />);
    expect(await screen.findByText("Page 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });
});

describe("charts and KPIs", () => {
  it("provide data tables for assistive technology", async () => {
    const { container } = mount(
      <>
        <Sparkline label="Calls" values={[1, 3, 2]} labels={["Mon", "Tue", "Wed"]} />
        <BarList label="Denies" data={[{ label: "Not approved", value: 41 }, { label: "Rate limited", value: 9 }]} />
        <Donut label="Tiers" data={[{ label: "G", value: 3 }, { label: "K", value: 1 }]} centerLabel="apps" />
      </>,
    );
    expect(await screen.findByRole("table", { name: "Calls" })).toHaveTextContent("Tue3");
    expect(screen.getByRole("table", { name: "Denies" })).toHaveTextContent("Not approved41");
    expect(screen.getByRole("table", { name: "Tiers" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Tiers" })).toHaveTextContent("G3");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("states a KPI change in words, coloured by whether it is good", async () => {
    mount(<Stat label="Open reviews" value="14" delta={-0.12} goodDirection="down" />);
    expect(await screen.findByText(/^down by 12\s?%$/u)).toBeInTheDocument();
    expect(document.querySelector(".stat__delta--good")).not.toBeNull();
  });
});

describe("flows and code", () => {
  it("marks the current step", async () => {
    mount(<Stepper label="Publish" current={1} steps={[{ id: "a", label: "Checks" }, { id: "b", label: "Review" }, { id: "c", label: "Release" }]} />);
    const list = await screen.findByRole("list", { name: "Publish" });
    const items = within(list).getAllByRole("listitem");
    expect(items[1]).toHaveAttribute("aria-current", "step");
    expect(items[0]).toHaveTextContent("(complete)");
  });

  it("renders timeline entries with machine-readable times", async () => {
    mount(<Timeline label="Trail" items={[{ id: "1", title: "Released", at: "2026-11-13T09:00:00Z", actor: "Max" }]} />);
    const time = (await screen.findByRole("list", { name: "Trail" })).querySelector("time");
    expect(time).toHaveAttribute("dateTime", "2026-11-13T09:00:00Z");
  });

  it("copies code to the clipboard", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mount(<CodeBlock title="papaia-studio.yaml" code={"a: 1\nb: 2"} lineNumbers />);
    await userEvent.click(await screen.findByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("a: 1\nb: 2");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("counts diff lines and labels them for screen readers", async () => {
    const file = {
      path: "a.ts",
      status: "modified" as const,
      binary: false,
      hunks: [{ header: "@@", lines: [{ op: "+" as const, text: "x" }, { op: "-" as const, text: "y" }, { op: "+" as const, text: "z" }] }],
    };
    expect(diffStats(file)).toEqual({ added: 2, removed: 1 });
    mount(<DiffView files={[file]} />);
    expect(await screen.findByText("2 lines added, 1 line removed")).toBeInTheDocument();
  });

  it("renders the lines of a runtime file when it is opened", async () => {
    const file = { path: "vendor/runtime.js", status: "added" as const, binary: false, hunks: [{ header: "@@", lines: [{ op: "+" as const, text: "const runtime = 1;" }] }] };
    mount(<DiffView files={[file]} />);
    expect(await screen.findByText("1 line added, 0 lines removed")).toBeInTheDocument();
    expect(screen.queryByText("const runtime = 1;")).toBeNull();
    await userEvent.click(screen.getByText("vendor/runtime.js"));
    expect(await screen.findByText("const runtime = 1;")).toBeInTheDocument();
  });
});
