/**
 * Buttons, form controls, combobox, tooltip, tabs, menus, popovers.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { Button, IconButton } from "../../src/components/Button";
import { Combobox } from "../../src/components/Combobox";
import { DropdownMenu } from "../../src/components/DropdownMenu";
import { Checkbox, ChoiceGroup, RadioGroup, SelectField, Switch, TextArea, TextField } from "../../src/components/Form";
import { Popover } from "../../src/components/Popover";
import { Tabs } from "../../src/components/Tabs";
import { Tooltip } from "../../src/components/Tooltip";
import { axe } from "../utils";
import { mount } from "./helpers";

describe("Button", () => {
  it("defaults to type=button and announces busy without losing its name", async () => {
    const onClick = vi.fn();
    mount(
      <>
        <Button onClick={onClick}>Save</Button>
        <Button busy>Publishing</Button>
      </>,
    );
    const save = await screen.findByRole("button", { name: "Save" });
    expect(save).toHaveAttribute("type", "button");
    await userEvent.click(save);
    expect(onClick).toHaveBeenCalledOnce();
    const busy = screen.getByRole("button", { name: "Publishing" });
    expect(busy).toHaveAttribute("aria-busy", "true");
    expect(busy).toBeDisabled();
  });

  it("gives icon buttons an accessible name and a tooltip on keyboard focus", async () => {
    mount(<IconButton icon="pencil" label="Edit" />);
    const button = await screen.findByRole("button", { name: "Edit" });
    await userEvent.tab();
    expect(button).toHaveFocus();
    // The tooltip repeats the name and is hidden from assistive technology.
    expect(document.querySelector(".tooltip")).toHaveTextContent("Edit");
    expect(document.querySelector(".tooltip")).toHaveAttribute("aria-hidden", "true");
  });
});

describe("Tooltip", () => {
  it("describes its trigger, and Escape dismisses it without moving focus", async () => {
    mount(
      <Tooltip content="Only data owners approve personal data.">
        <button type="button">Why?</button>
      </Tooltip>,
    );
    const trigger = await screen.findByRole("button", { name: "Why?" });
    await userEvent.tab();
    const tip = await screen.findByRole("tooltip");
    expect(trigger).toHaveAttribute("aria-describedby", tip.id);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(trigger).toHaveFocus();
  });
});

describe("form controls", () => {
  function Form(): React.ReactNode {
    const [name, setName] = useState("");
    const [text, setText] = useState("");
    const [sel, setSel] = useState("a");
    const [checked, setChecked] = useState(false);
    const [on, setOn] = useState(false);
    const [radio, setRadio] = useState("x");
    const [multi, setMulti] = useState<string[]>([]);
    return (
      <form>
        <TextField label="Name" value={name} onChange={setName} required hint="Shown in the catalog." error={name === "" ? "Required" : undefined} />
        <TextArea label="Purpose" value={text} onChange={setText} maxLength={20} showCount />
        <SelectField label="Reach" value={sel} onChange={setSel} options={[{ value: "a", label: "A" }, { value: "b", label: "B" }]} />
        <Checkbox label="Notify" checked={checked} onChange={setChecked} description="One message" />
        <Switch label="Maintenance" checked={on} onChange={setOn} />
        <RadioGroup label="Audience" value={radio} onChange={setRadio} variant="cards" options={[{ value: "x", label: "X", description: "first" }, { value: "y", label: "Y" }]} />
        <ChoiceGroup label="Formats" multiple selected={multi} onChange={setMulti} options={[{ value: "csv", label: "CSV" }, { value: "pdf", label: "PDF" }]} />
      </form>
    );
  }

  it("labels every control, links hints and errors, and states required in text", async () => {
    const { container } = mount(<Form />);
    const name = await screen.findByRole("textbox", { name: /Name/u });
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveAccessibleDescription("Shown in the catalog. Required");
    expect(screen.getByText("(required)", { exact: false })).toBeInTheDocument();
    await userEvent.type(name, "Purchase");
    expect(name).not.toHaveAttribute("aria-invalid");
    await userEvent.type(screen.getByRole("textbox", { name: "Purpose" }), "abc");
    expect(screen.getByText("3 / 20")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Reach" }), "b");
    expect(screen.getByRole("combobox", { name: "Reach" })).toHaveValue("b");
    await userEvent.click(screen.getByRole("checkbox", { name: "Notify" }));
    expect(screen.getByRole("checkbox", { name: "Notify" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Notify" })).toHaveAccessibleDescription("One message");
    const sw = screen.getByRole("switch", { name: "Maintenance" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    await userEvent.click(sw);
    expect(sw).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("radio", { name: "Y" }));
    expect(screen.getByRole("radio", { name: "Y" })).toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "CSV" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "PDF" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "CSV" }));
    expect(screen.getByRole("checkbox", { name: "PDF" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "CSV" })).not.toBeChecked();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("marks an indeterminate checkbox as mixed", async () => {
    mount(<Checkbox label="All" checked={false} indeterminate onChange={() => undefined} />);
    const box = await screen.findByRole("checkbox", { name: "All" });
    expect((box as HTMLInputElement).indeterminate).toBe(true);
  });
});

describe("Combobox", () => {
  function Picker({ onChange }: { readonly onChange: (v: string | null) => void }): React.ReactNode {
    const [value, setValue] = useState<string | null>(null);
    return (
      <Combobox
        label="Data view"
        value={value}
        onChange={(v) => {
          setValue(v);
          onChange(v);
        }}
        options={[
          { value: "orders", label: "Open orders" },
          { value: "suppliers", label: "Suppliers" },
          { value: "headcount", label: "Headcount", description: "Aggregated" },
        ]}
      />
    );
  }

  it("filters as you type and selects with the keyboard via aria-activedescendant", async () => {
    const onChange = vi.fn();
    mount(<Picker onChange={onChange} />);
    const input = await screen.findByRole("combobox", { name: "Data view" });
    await userEvent.click(input);
    expect(input).toHaveAttribute("aria-expanded", "true");
    await userEvent.type(input, "sup");
    const list = screen.getByRole("listbox", { name: "Data view" });
    expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual(["Suppliers"]);
    await userEvent.keyboard("{ArrowDown}");
    expect(input.getAttribute("aria-activedescendant")).toBe(within(list).getByRole("option").id);
    await userEvent.keyboard("{Enter}");
    expect(onChange).toHaveBeenCalledWith("suppliers");
    expect(input).toHaveValue("Suppliers");
    expect(input).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("restores the selected label on blur and says when nothing matches", async () => {
    mount(<Picker onChange={() => undefined} />);
    const input = await screen.findByRole("combobox", { name: "Data view" });
    await userEvent.type(input, "zzz");
    expect(screen.getByText("No matches")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await userEvent.keyboard("{Escape}");
    expect(input).toHaveValue("");
  });
});

describe("Tabs", () => {
  it("moves with arrow keys, Home and End and keeps only the selected tab focusable", async () => {
    function T(): React.ReactNode {
      const [sel, setSel] = useState("a");
      return (
        <Tabs
          label="Sections"
          selected={sel}
          onSelect={setSel}
          items={[
            { id: "a", label: "Overview", content: <p>A</p> },
            { id: "b", label: "Access", count: 3, content: <p>B</p> },
            { id: "c", label: "History", content: <p>C</p> },
          ]}
        />
      );
    }
    mount(<T />);
    const first = await screen.findByRole("tab", { name: "Overview" });
    first.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: /Access/u })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("B");
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "History" })).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Home}");
    expect(first).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "History" })).toHaveAttribute("tabindex", "-1");
  });

  it("makes the panel focusable only while its content has nothing focusable", async () => {
    function T(): React.ReactNode {
      const [sel, setSel] = useState("text");
      return (
        <Tabs
          label="Sections"
          selected={sel}
          onSelect={setSel}
          items={[
            { id: "text", label: "Text", content: <p>Plain text</p> },
            { id: "form", label: "Form", content: <button type="button">Save</button> },
          ]}
        />
      );
    }
    mount(<T />);
    expect(await screen.findByRole("tabpanel")).toHaveAttribute("tabindex", "0");
    await userEvent.click(screen.getByRole("tab", { name: "Form" }));
    await waitFor(() => {
      expect(screen.getByRole("tabpanel")).not.toHaveAttribute("tabindex");
    });
    await userEvent.click(screen.getByRole("tab", { name: "Text" }));
    await waitFor(() => {
      expect(screen.getByRole("tabpanel")).toHaveAttribute("tabindex", "0");
    });
  });
});

describe("DropdownMenu", () => {
  it("follows the menu button pattern", async () => {
    const onEdit = vi.fn();
    const onToggle = vi.fn();
    mount(
      <DropdownMenu
        label="App actions"
        triggerText="Actions"
        items={[
          { id: "edit", label: "Edit", onSelect: onEdit },
          { id: "dis", label: "Disabled", disabled: true },
          { type: "separator", id: "s" },
          { type: "checkbox", id: "col", label: "Owner column", checked: true, onChange: onToggle },
          { id: "kill", label: "Switch off", danger: true },
        ]}
      />,
    );
    const trigger = await screen.findByRole("button", { name: "Actions" });
    expect(trigger).toHaveAttribute("aria-haspopup", "menu");
    trigger.focus();
    await userEvent.keyboard("{ArrowDown}");
    const menu = screen.getByRole("menu", { name: "App actions" });
    expect(within(menu).getByRole("menuitem", { name: "Edit" })).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(within(menu).getByRole("menuitemcheckbox", { name: "Owner column" })).toHaveFocus();
    await userEvent.keyboard(" ");
    expect(onToggle).toHaveBeenCalledWith(false);
    expect(screen.getByRole("menu")).toBeInTheDocument();
    await userEvent.keyboard("{End}");
    expect(within(menu).getByRole("menuitem", { name: "Switch off" })).toHaveFocus();
    await userEvent.keyboard("e");
    expect(within(menu).getByRole("menuitem", { name: "Edit" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(onEdit).toHaveBeenCalledOnce();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(screen.getByRole("menuitem", { name: "Switch off" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
  });
});

describe("Popover", () => {
  it("moves focus into the panel and returns it on Escape", async () => {
    mount(
      <Popover label="Filters" trigger={(p) => <button type="button" {...p}>Filters</button>}>
        <button type="button">Apply</button>
      </Popover>,
    );
    const trigger = await screen.findByRole("button", { name: "Filters" });
    await userEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Apply" })).toHaveFocus();
    });
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Filters" })).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("closes on a press outside", async () => {
    mount(
      <>
        <p>outside</p>
        <Popover label="Filters" trigger={(p) => <button type="button" {...p}>Filters</button>}>
          <p>inside</p>
        </Popover>
      </>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Filters" }));
    expect(screen.getByRole("dialog", { name: "Filters" })).toBeInTheDocument();
    await userEvent.click(screen.getByText("outside"));
    expect(screen.queryByRole("dialog", { name: "Filters" })).toBeNull();
  });
});
