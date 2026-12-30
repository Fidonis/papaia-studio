/**
 * Left pane of the simple workspace: the block palette and the outline.
 *
 * Blocks are added with a click (after the selected block) or by dragging a
 * palette entry onto the outline. The outline lists screens and their
 * blocks; blocks are reordered by dragging or, for keyboard and screen
 * reader users, with "move up" and "move down" buttons. Every move is
 * announced.
 */
import { type ReactNode, useEffect, useRef, useState } from "react";

import { Button, IconButton } from "../../../components/Button";
import { DropdownMenu } from "../../../components/DropdownMenu";
import { Icon, type IconName } from "../../../components/Icon";
import { useI18n } from "../../../i18n";
import { useBlockName, useDefaultTexts, useEditor, useProcessEntries } from "./context";
import type { ProcessStart } from "../processes/api";
import { useWorkflowChoice } from "./WorkflowChoice";
import { addBlock, addScreen, type BlockType, findBlock, moveBlock, moveBlockToScreen, moveScreen, paletteFor, type PaletteType, removeScreen } from "./model";

export const BLOCK_ICONS: Readonly<Record<BlockType, IconName>> = {
  heading: "file-text",
  text: "file-pen-line",
  kpi: "gauge",
  chart: "chart-column",
  table: "table-2",
  form: "clipboard-check",
  checklist: "list-checks",
  custom: "file-code",
  documents: "file-search",
  page: "book-open",
  ask: "circle-help",
  workflow: "workflow",
  filter: "list-filter",
  status: "activity",
  requests: "inbox",
  document: "scan-eye",
  assignments: "users",
};

const DRAG_NEW = "application/x-papaia-new-block";
const DRAG_MOVE = "application/x-papaia-move-block";

export interface OutlineProps {
  readonly screenId: string;
  readonly selected: string | undefined;
  readonly onScreen: (id: string) => void;
  /** Announces a change to screen reader users (live region of the workspace). */
  readonly announce: (message: string) => void;
}

type PaletteProps = Omit<OutlineProps, "onScreen">;

export function Palette({ screenId, selected, announce }: PaletteProps): ReactNode {
  const { t } = useI18n();
  const { screens, change, select, added } = useEditor();
  const texts = useDefaultTexts();
  const { start, reasonFor } = useProcessEntries();
  const choice = useWorkflowChoice();
  const types = paletteFor(screens);
  const reasons = [...new Set(types.flatMap((type) => reasonFor(type) ?? []))];
  const add = (type: PaletteType): void => {
    const reason = reasonFor(type);
    if (reason !== undefined) {
      announce(reason);
      return;
    }
    const present = type === "filter" ? addBlock(screens, screenId, type, texts) : undefined;
    if (present?.screens === screens) {
      // Every field of the page is filtered already: show the filter instead of adding an empty one.
      select(present.id);
      announce(t("simple.palette.nothingToFilter"));
      return;
    }
    if (type === "workflow" && choice.ask((chosen) => { insert(type, chosen); })) return;
    insert(type, start);
  };
  const insert = (type: PaletteType, process: ProcessStart | undefined): void => {
    let id: string | undefined;
    const step = t("simple.history.added", { name: t(`simple.blocks.${type}`) });
    change(
      step,
      (s) => {
        const after = findBlock(s, selected);
        const r = addBlock(s, screenId, type, texts, after?.screen.id === screenId ? after.index + 1 : undefined, process);
        id = r.id;
        return r.screens;
      },
      { separate: true },
    );
    if (id !== undefined) select(id);
    if (id !== undefined && added !== undefined) added(id, step);
    else announce(t("simple.outline.addedAnnounce", { name: t(`simple.blocks.${type}`) }));
  };
  return (
    <section className="simple-pane simple-palette" aria-labelledby="simple-palette-title" data-tour="simple-palette">
      <h2 id="simple-palette-title" className="simple-pane__title">
        {t("simple.palette.title")}
      </h2>
      <p className="meta">{t(screens.display === undefined ? "simple.palette.hint" : "simple.palette.displayHint")}</p>
      <ul className="simple-palette__list">
        {types.map((type) => (
          <li key={type}>
            <button
              type="button"
              className="simple-palette__item"
              aria-disabled={reasonFor(type) === undefined ? undefined : true}
              aria-describedby={reasonFor(type) === undefined ? undefined : "simple-palette-reason"}
              draggable={reasonFor(type) === undefined}
              onDragStart={(e) => {
                e.dataTransfer.setData(DRAG_NEW, type);
                e.dataTransfer.effectAllowed = "copy";
              }}
              onClick={() => {
                add(type);
              }}
              aria-label={t("simple.palette.add", { name: t(`simple.blocks.${type}`) })}
            >
              <Icon name={BLOCK_ICONS[type]} />
              <span>{t(`simple.blocks.${type}`)}</span>
            </button>
          </li>
        ))}
      </ul>
      {reasons.length === 0 ? null : (
        <p id="simple-palette-reason" className="meta simple-palette__reason">
          {reasons.join(" ")}
        </p>
      )}
      {choice.dialog}
    </section>
  );
}

export function Outline({ screenId, selected, onScreen, announce }: OutlineProps): ReactNode {
  const { t } = useI18n();
  const { screens, change, select, added, fresh } = useEditor();
  const texts = useDefaultTexts();
  const { start, reasonFor } = useProcessEntries();
  const choice = useWorkflowChoice();
  const blockName = useBlockName();
  const [dropAt, setDropAt] = useState<{ screen: string; index: number } | undefined>();

  const move = (id: string, to: number, total: number): void => {
    const found = findBlock(screens, id);
    if (found === undefined || to < 0 || to >= total || to === found.index) return;
    const name = blockName(found.block);
    change(t("simple.history.moved", { name: t(`simple.blocks.${found.block.type}`) }), (s) => moveBlock(s, id, to));
    announce(t("simple.outline.movedAnnounce", { name: name, position: to + 1, total }));
  };

  // Keyboard alternative to dragging a block onto another page (WCAG 2.5.7).
  const moveToScreen = (id: string, target: string): void => {
    const found = findBlock(screens, id);
    const page = screens.screens.find((s) => s.id === target);
    if (found === undefined || page === undefined) return;
    change(t("simple.history.moved", { name: t(`simple.blocks.${found.block.type}`) }), (s) => moveBlockToScreen(s, id, target));
    onScreen(target);
    select(id);
    announce(t("simple.outline.movedToScreenAnnounce", { name: blockName(found.block), screen: page.title }));
  };

  const onDrop = (data: DataTransfer, screen: string, index: number): void => {
    setDropAt(undefined);
    const fresh = data.getData(DRAG_NEW);
    const moving = data.getData(DRAG_MOVE);
    if (fresh !== "" && (paletteFor(screens) as readonly string[]).includes(fresh)) {
      const type = fresh as PaletteType;
      const reason = reasonFor(type);
      if (reason !== undefined) {
        announce(reason);
        return;
      }
      const drop = (process: ProcessStart | undefined): void => {
        let id: string | undefined;
        const step = t("simple.history.added", { name: t(`simple.blocks.${type}`) });
        change(
          step,
          (s) => {
            const r = addBlock(s, screen, type, texts, index, process);
            id = r.id;
            return r.screens;
          },
          { separate: true },
        );
        onScreen(screen);
        if (id !== undefined) select(id);
        if (id !== undefined && added !== undefined) added(id, step);
        else announce(t("simple.outline.addedAnnounce", { name: t(`simple.blocks.${type}`) }));
      };
      if (type === "workflow" && choice.ask(drop)) return;
      drop(start);
      return;
    }
    const found = moving === "" ? undefined : findBlock(screens, moving);
    if (found?.screen.id !== screen) return;
    const target = index > found.index ? index - 1 : index;
    move(moving, target, found.screen.blocks.length);
  };

  // Drop targets carry `data-drop-screen` and `data-drop-index`; the listeners sit on
  // the section (native events, so list items stay plain, non-interactive elements).
  const section = useRef<HTMLElement>(null);
  const handlers = useRef({ onDrop });
  useEffect(() => {
    handlers.current = { onDrop };
  });
  useEffect(() => {
    const element = section.current;
    if (element === null) return undefined;
    const targetOf = (event: DragEvent): { screen: string; index: number } | undefined => {
      const target = event.target instanceof Element ? event.target.closest<HTMLElement>("[data-drop-screen]") : null;
      const screen = target?.dataset["dropScreen"];
      const index = Number(target?.dataset["dropIndex"]);
      return screen === undefined || Number.isNaN(index) ? undefined : { screen, index };
    };
    const accepts = (event: DragEvent): boolean => {
      const types = event.dataTransfer?.types ?? [];
      return types.includes(DRAG_NEW) || types.includes(DRAG_MOVE);
    };
    const over = (event: DragEvent): void => {
      const target = targetOf(event);
      if (target === undefined || !accepts(event) || event.dataTransfer === null) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = event.dataTransfer.types.includes(DRAG_NEW) ? "copy" : "move";
      setDropAt((current) => (current?.screen === target.screen && current.index === target.index ? current : target));
    };
    const drop = (event: DragEvent): void => {
      const target = targetOf(event);
      if (target === undefined || event.dataTransfer === null) return;
      event.preventDefault();
      handlers.current.onDrop(event.dataTransfer, target.screen, target.index);
    };
    const leave = (event: DragEvent): void => {
      if (event.target === element) setDropAt(undefined);
    };
    element.addEventListener("dragover", over);
    element.addEventListener("drop", drop);
    element.addEventListener("dragleave", leave);
    return () => {
      element.removeEventListener("dragover", over);
      element.removeEventListener("drop", drop);
      element.removeEventListener("dragleave", leave);
    };
  }, []);

  return (
    <section ref={section} className="simple-pane simple-outline" aria-labelledby="simple-outline-title" data-tour="simple-outline">
      <h2 id="simple-outline-title" className="simple-pane__title">
        {t("simple.outline.title")}
      </h2>
      <ol className="simple-outline__screens">
        {screens.screens.map((screen, si) => (
          <li key={screen.id} className="simple-outline__screen">
            <div className="simple-outline__screen-head">
              <button
                type="button"
                className="simple-outline__screen-name"
                aria-current={screen.id === screenId ? "page" : undefined}
                onClick={() => {
                  onScreen(screen.id);
                  select(undefined);
                }}
              >
                <Icon name="app-window" />
                {screen.title}
              </button>
              {screens.screens.length > 1 ? (
                <span className="simple-outline__actions">
                  <IconButton icon="arrow-up" size="sm" label={t("simple.outline.screenUp", { screen: screen.title })} disabled={si === 0} onClick={() => { change(t("simple.history.screenMoved"), (s) => moveScreen(s, screen.id, si - 1)); }} />
                  <IconButton icon="arrow-down" size="sm" label={t("simple.outline.screenDown", { screen: screen.title })} disabled={si === screens.screens.length - 1} onClick={() => { change(t("simple.history.screenMoved"), (s) => moveScreen(s, screen.id, si + 1)); }} />
                  <IconButton
                    icon="trash-2"
                    size="sm"
                    label={t("simple.outline.removeScreen", { screen: screen.title })}
                    disabled={screen.blocks.length > 0}
                    onClick={() => {
                      change(t("simple.history.screenRemoved"), (s) => removeScreen(s, screen.id));
                      if (screen.id === screenId) onScreen(screens.screens.find((x) => x.id !== screen.id)?.id ?? screenId);
                    }}
                  />
                </span>
              ) : null}
            </div>
            <ol
              className="simple-outline__blocks"
              aria-label={t("simple.outline.blocksOf", { screen: screen.title })}
              data-drop-screen={screen.id}
              data-drop-index={screen.blocks.length}
            >
              {screen.blocks.length === 0 ? <li className="simple-outline__empty meta">{t("simple.outline.empty")}</li> : null}
              {screen.blocks.map((block, index) => {
                const name = blockName(block);
                const isDrop = dropAt?.screen === screen.id && dropAt.index === index;
                return (
                  <li
                    key={block.id}
                    className={`simple-outline__block${block.id === selected ? " simple-outline__block--selected" : ""}${block.id === fresh ? " simple-outline__block--new" : ""}${isDrop ? " simple-outline__block--drop" : ""}`}
                    data-drop-screen={screen.id}
                    data-drop-index={index}
                  >
                    <span
                      className="simple-outline__handle"
                      draggable
                      aria-hidden="true"
                      onDragStart={(e) => {
                        e.dataTransfer.setData(DRAG_MOVE, block.id);
                        e.dataTransfer.effectAllowed = "move";
                      }}
                    >
                      <Icon name="ellipsis" />
                    </span>
                    <button
                      type="button"
                      className="simple-outline__block-name"
                      aria-pressed={block.id === selected}
                      draggable
                      onDragStart={(e) => {
                        e.dataTransfer.setData(DRAG_MOVE, block.id);
                        e.dataTransfer.effectAllowed = "move";
                      }}
                      onClick={() => {
                        onScreen(screen.id);
                        select(block.id);
                      }}
                    >
                      <Icon name={BLOCK_ICONS[block.type]} />
                      <span>{name}</span>
                      {block.id === fresh ? (
                        <span className="badge badge--success simple-outline__new" aria-hidden="true">
                          {t("simple.outline.new")}
                        </span>
                      ) : null}
                    </button>
                    <span className="simple-outline__actions">
                      <IconButton icon="arrow-up" size="sm" label={t("simple.outline.up", { name: name })} disabled={index === 0} onClick={() => { move(block.id, index - 1, screen.blocks.length); }} />
                      <IconButton icon="arrow-down" size="sm" label={t("simple.outline.down", { name: name })} disabled={index === screen.blocks.length - 1} onClick={() => { move(block.id, index + 1, screen.blocks.length); }} />
                      {screens.screens.length > 1 ? (
                        <DropdownMenu
                          label={t("simple.outline.moveTo", { name: name })}
                          triggerIcon="arrow-right"
                          triggerSize="sm"
                          items={screens.screens
                            .filter((s) => s.id !== screen.id)
                            .map((s) => ({ id: s.id, label: s.title, onSelect: () => { moveToScreen(block.id, s.id); } }))}
                        />
                      ) : null}
                    </span>
                  </li>
                );
              })}
            </ol>
          </li>
        ))}
      </ol>
      <Button
        size="sm"
        icon="plus"
        disabled={screens.screens.length >= 12}
        onClick={() => {
          let id: string | undefined;
          const title = t("simple.outline.newScreen", { n: screens.screens.length + 1 });
          change(t("simple.history.screenAdded"), (s) => {
            const r = addScreen(s, title);
            id = r.id;
            return r.screens;
          });
          if (id !== undefined) onScreen(id);
        }}
      >
        {t("simple.outline.addScreen")}
      </Button>
      {choice.dialog}
    </section>
  );
}
