/** Small shapes that go with a text: a state is never told by colour alone. */
import type { ComponentChild } from "preact";

import type { StatusTone } from "../types.js";
import { html } from "./env.js";

/** Outline and sign per tone: circle with tick, triangle, octagon with cross, ring with dash. */
const TONES: Readonly<Record<StatusTone, readonly [outline: string, sign: string]>> = {
  good: ["M8 1a7 7 0 1 1 0 14A7 7 0 0 1 8 1Z", "M4.7 8.2 7 10.5l4.3-4.8"],
  warn: ["M8 1.2 15.4 14.6H.6Z", "M8 6v4M8 12.1v.2"],
  bad: ["M5.1 1h5.8L15 5.1v5.8L10.9 15H5.1L1 10.9V5.1Z", "M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8"],
  neutral: ["M2 2h12v12H2Z", "M5 8h6"],
};

export function ToneMark({ tone }: { tone: StatusTone }): ComponentChild {
  const [outline, sign] = TONES[tone];
  return html`<svg class=${`pb-mark pb-tone-${tone}`} viewBox="0 0 16 16" aria-hidden="true" focusable="false">
    <path class="pb-mark-outline" d=${outline} />
    <path class="pb-mark-sign" d=${sign} />
  </svg>`;
}

const ARROWS = { up: "M8 13V3M3.5 7.5 8 3l4.5 4.5", down: "M8 3v10M3.5 8.5 8 13l4.5-4.5", same: "M3 8h10" } as const;

export function ArrowMark({ direction }: { direction: keyof typeof ARROWS }): ComponentChild {
  return html`<svg class="pb-mark pb-arrow" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path class="pb-mark-line" d=${ARROWS[direction]} /></svg>`;
}

/** Microphone; the button next to it says what happens. */
export function MicMark(): ComponentChild {
  return html`<svg class="pb-mark pb-mic" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path class="pb-mark-line" d="M8 1.5a2.2 2.2 0 0 1 2.2 2.2v3.6a2.2 2.2 0 0 1-4.4 0V3.7A2.2 2.2 0 0 1 8 1.5ZM3.5 7.5a4.5 4.5 0 0 0 9 0M8 12v2.5M5.5 14.5h5" /></svg>`;
}

/** Marks of the refresh bar on phones, where the words have no room; their buttons carry the name. */
const BAR_MARKS = {
  refresh: "M13.6 8.6a5.6 5.6 0 1 1-1.5-4.4L13.7 6M13.7 2.4V6h-3.6",
  clock: "M8 2a6 6 0 1 1 0 12A6 6 0 0 1 8 2ZM8 4.8V8l2.3 1.4",
} as const;

export function BarMark({ shape }: { shape: keyof typeof BAR_MARKS }): ComponentChild {
  return html`<svg class="pb-mark pb-bar-mark" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path class="pb-mark-line" d=${BAR_MARKS[shape]} /></svg>`;
}
