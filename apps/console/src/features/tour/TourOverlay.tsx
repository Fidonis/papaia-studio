/**
 * The tour's overlay: a shade with a spotlight on the step's anchor and a
 * card with title, text, progress and Back / Next / Skip / Finish.
 *
 * Built on a native modal `<dialog>` that covers the viewport, so the page
 * behind it is inert and cannot be clicked while the tour runs, and the
 * overlay sits in the top layer above menus and drawers. Focus moves to the
 * step title on every step (screen readers announce it), stays inside the
 * card (Tab is trapped, focus that escapes is pulled back) and returns to
 * the opener when the tour ends (handled by the provider).
 *
 * Keyboard: Escape ends the tour, the arrow keys go back and forward.
 *
 * Positions are written to the elements through the CSSOM (`element.style`),
 * which the console's Content Security Policy allows; no style element or
 * style attribute is injected.
 */
import { type KeyboardEvent, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { Button } from "../../components/Button";
import { type MessageKey, useI18n } from "../../i18n";
import { shortcutLabel } from "../../components/CommandPalette";
import { trapTab } from "../../lib/focus";
import type { TourStep } from "./steps";
import "./tour.css";

/** Space between anchor and card, and the minimum distance to the viewport edge (px). */
const GAP = 12;
const MARGIN = 16;
/** Below this viewport width the card is docked to the bottom edge. */
const DOCK_WIDTH = 640;
/** Padding of the spotlight around the anchor (px). */
const PAD = 6;
/** How often the anchor is looked up and measured while a step is shown (ms). */
const POLL_MS = 150;

export interface Rect {
  readonly top: number;
  readonly left: number;
  readonly width: number;
  readonly height: number;
}

export type Placement = "center" | "docked" | "bottom" | "top" | "right" | "left";

/** Whether the user asked for reduced motion. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function isShown(el: HTMLElement): boolean {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

/** The first anchor of `names` that is on screen, with its preference rank. */
export function findAnchor(names: readonly string[]): { readonly el: HTMLElement; readonly rank: number } | null {
  for (const [rank, name] of names.entries()) {
    const el = document.querySelector<HTMLElement>(`[data-tour="${name}"]`);
    if (el !== null && isShown(el)) return { el, rank };
  }
  return null;
}

/**
 * Where the card goes: below the anchor if it fits, else above, else to the
 * right or left, else centred. Coordinates are viewport pixels.
 */
export function placeCard(
  anchor: Rect | null,
  card: { readonly width: number; readonly height: number },
  view: { readonly width: number; readonly height: number },
): { readonly placement: Placement; readonly top?: number; readonly left?: number } {
  if (view.width < DOCK_WIDTH) return { placement: "docked" };
  if (anchor === null) return { placement: "center" };
  const clamp = (value: number, min: number, max: number): number => Math.max(min, Math.min(value, Math.max(min, max)));
  const left = clamp(anchor.left, MARGIN, view.width - card.width - MARGIN);
  const top = clamp(anchor.top, MARGIN, view.height - card.height - MARGIN);
  const bottom = anchor.top + anchor.height;
  const right = anchor.left + anchor.width;
  if (bottom + GAP + card.height <= view.height - MARGIN) return { placement: "bottom", top: bottom + GAP, left };
  if (anchor.top - GAP - card.height >= MARGIN) return { placement: "top", top: anchor.top - GAP - card.height, left };
  if (right + GAP + card.width <= view.width - MARGIN) return { placement: "right", top, left: right + GAP };
  if (anchor.left - GAP - card.width >= MARGIN) return { placement: "left", top, left: anchor.left - GAP - card.width };
  return { placement: "center" };
}

function sameRect(a: Rect | null, b: Rect | null): boolean {
  if (a === null || b === null) return a === b;
  return a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height;
}

/**
 * Looks up the step's anchor and keeps measuring it while the step is shown:
 * pages load lazily and lists fill in after navigation, so the preferred
 * anchor may appear (or move) a moment later.
 */
function useAnchorRect(step: TourStep, stepIndex: number): Rect | null {
  const [state, setState] = useState<{ readonly index: number; readonly rect: Rect | null }>({ index: -1, rect: null });
  useEffect(() => {
    let current: HTMLElement | null = null;
    let last: Rect | null = null;
    const measure = (): void => {
      const found = findAnchor(step.targets);
      if (found !== null && found.el !== current) {
        current = found.el;
        if (typeof found.el.scrollIntoView === "function") {
          found.el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
        }
      }
      if (found === null) current = null;
      const r = found?.el.getBoundingClientRect();
      const rect = r === undefined ? null : { top: r.top, left: r.left, width: r.width, height: r.height };
      if (!sameRect(rect, last)) {
        last = rect;
        setState({ index: stepIndex, rect });
      }
    };
    // First lookup right after the page rendered, then keep following it.
    const first = window.setTimeout(measure, 0);
    const timer = window.setInterval(measure, POLL_MS);
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [step, stepIndex]);
  return state.index === stepIndex ? state.rect : null;
}

export interface TourOverlayProps {
  readonly steps: readonly TourStep[];
  readonly index: number;
  readonly onBack: () => void;
  readonly onNext: () => void;
  /** Ends the tour before the last step (Skip, Escape). */
  readonly onSkip: () => void;
  /** Ends the tour on the last step. */
  readonly onFinish: () => void;
}

export function TourOverlay({ steps, index, onBack, onNext, onSkip, onFinish }: TourOverlayProps): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const spot = useRef<HTMLDivElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const step = steps[index];
  const total = steps.length;
  const last = index === total - 1;
  const rect = useAnchorRect(step ?? steps[0] ?? { id: "welcome", section: "welcome", targets: [] }, index);

  // Open as a modal once; React state is the source of truth for closing.
  useEffect(() => {
    const el = dialog.current;
    if (el === null) return undefined;
    if (!el.open) el.showModal();
    const onCancel = (event: Event): void => {
      if (event.target !== el) return;
      event.preventDefault();
      onSkip();
    };
    el.addEventListener("cancel", onCancel);
    return () => {
      el.removeEventListener("cancel", onCancel);
    };
  }, [onSkip]);

  useEffect(() => {
    const el = dialog.current;
    return () => {
      if (el?.open === true) el.close();
    };
  }, []);

  // Focus the step title on every step, and pull back focus that leaves the
  // card (the page moves focus to its heading after a route change).
  useEffect(() => {
    title.current?.focus();
  }, [index]);
  useEffect(() => {
    const onFocusIn = (event: FocusEvent): void => {
      const el = dialog.current;
      if (el !== null && event.target instanceof Node && !el.contains(event.target)) title.current?.focus();
    };
    document.addEventListener("focusin", onFocusIn);
    return () => {
      document.removeEventListener("focusin", onFocusIn);
    };
  }, []);

  // Place the spotlight and the card. Written to the CSSOM directly: no
  // re-render, and nothing CSP treats as inline style.
  useLayoutEffect(() => {
    const cardEl = card.current;
    const spotEl = spot.current;
    if (cardEl === null) return;
    const view = { width: window.innerWidth, height: window.innerHeight };
    if (spotEl !== null && rect !== null) {
      spotEl.style.top = `${String(rect.top - PAD)}px`;
      spotEl.style.left = `${String(rect.left - PAD)}px`;
      spotEl.style.width = `${String(rect.width + 2 * PAD)}px`;
      spotEl.style.height = `${String(rect.height + 2 * PAD)}px`;
    }
    const padded = rect === null ? null : { top: rect.top - PAD, left: rect.left - PAD, width: rect.width + 2 * PAD, height: rect.height + 2 * PAD };
    const place = placeCard(padded, { width: cardEl.offsetWidth, height: cardEl.offsetHeight }, view);
    cardEl.dataset["placement"] = place.placement;
    cardEl.style.top = place.top === undefined ? "" : `${String(place.top)}px`;
    cardEl.style.left = place.left === undefined ? "" : `${String(place.left)}px`;
  }, [rect, index]);

  if (step === undefined) return null;

  const onKeyDown = (event: KeyboardEvent<HTMLDialogElement>): void => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onSkip();
      return;
    }
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      event.preventDefault();
      if (last) onFinish();
      else onNext();
      return;
    }
    if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      event.preventDefault();
      if (index > 0) onBack();
      return;
    }
    if (card.current !== null) trapTab(event, card.current);
  };

  const titleKey: MessageKey = `tour.steps.${step.id}.title`;
  const bodyKey: MessageKey = `tour.steps.${step.id}.body`;

  return (
    // The dialog handles the tour's keys for everything inside it (dialog pattern).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={dialog}
      className="tour"
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      onKeyDown={onKeyDown}
    >
      {/* Distinct keys: reusing the spotlight's node for the shade would keep its
          inline geometry, and the shade would only cover the old anchor. */}
      {rect === null ? (
        <div key="shade" className="tour__shade" data-testid="tour-shade" />
      ) : (
        <div key="spotlight" ref={spot} className="tour__spotlight" data-testid="tour-spotlight" />
      )}
      <div ref={card} className="tour__card" data-placement="center">
        <p className="tour__eyebrow">{t(`tour.sections.${step.section}`)}</p>
        <h2 ref={title} id={`${id}-title`} className="tour__title" tabIndex={-1}>
          {t(titleKey)}
        </h2>
        <p id={`${id}-body`} className="tour__body">
          {t(bodyKey, { shortcut: shortcutLabel("K") })}
        </p>
        <div className="tour__foot">
          <p className="tour__progress" aria-live="polite" aria-atomic="true">
            {t("tour.progress", { current: index + 1, total })}
          </p>
          <div className="tour__actions">
            {last ? null : (
              <Button variant="ghost" size="sm" onClick={onSkip}>
                {t("tour.skip")}
              </Button>
            )}
            {index > 0 ? (
              <Button size="sm" icon="chevron-left" onClick={onBack}>
                {t("tour.back")}
              </Button>
            ) : null}
            {last ? (
              <Button variant="primary" size="sm" icon="check" onClick={onFinish}>
                {t("tour.finish")}
              </Button>
            ) : (
              <Button variant="primary" size="sm" iconEnd="chevron-right" onClick={onNext}>
                {t("tour.next")}
              </Button>
            )}
          </div>
        </div>
        <p className="tour__hint">{t("tour.keyboardHint")}</p>
      </div>
    </dialog>
  );
}
