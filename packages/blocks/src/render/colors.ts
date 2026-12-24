/** Colours of the values in charts: the same value of a field has the same colour in every chart of the app. */

/** Colours that can be told apart; everything beyond is "other". */
export const COLORS = 6;

export class ColorSlots {
  private readonly fields = new Map<string, Map<string, number>>();

  /**
   * A colour (0 to 5) for each of at most six values. A value keeps the one it
   * got first; when two values of one chart would share a colour, the later one
   * takes a free one.
   */
  slots(field: string, shown: readonly string[], known: readonly string[] = shown): number[] {
    const slots = this.fields.get(field) ?? new Map<string, number>();
    this.fields.set(field, slots);
    for (const key of known.length <= COLORS ? known : shown) {
      if (!slots.has(key)) slots.set(key, slots.size);
    }
    const taken = new Set<number>();
    const wanted = shown.map((key) => {
      const slot = slots.get(key);
      if (slot === undefined || slot >= COLORS || taken.has(slot)) return undefined;
      taken.add(slot);
      return slot;
    });
    return wanted.map((slot) => {
      if (slot !== undefined) return slot;
      const free = Array.from({ length: COLORS }, (_, i) => i).find((i) => !taken.has(i)) ?? COLORS - 1;
      taken.add(free);
      return free;
    });
  }
}
