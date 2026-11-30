/**
 * Ranking for the command palette and comboboxes: case- and accent-insensitive
 * subsequence matching with bonuses for word starts and contiguous runs.
 * Returns `null` when `query` is not a subsequence of `text`.
 */
export function normalize(value: string): string {
  return value.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

export function fuzzyScore(query: string, text: string): number | null {
  const q = normalize(query.trim());
  if (q === "") return 0;
  const t = normalize(text);
  const direct = t.indexOf(q);
  if (direct >= 0) return 1000 - direct * 2 - (t.length - q.length) * 0.1 + (direct === 0 || t[direct - 1] === " " ? 200 : 0);
  let score = 0;
  let ti = 0;
  let run = 0;
  for (const ch of q) {
    if (ch === " ") continue;
    const found = t.indexOf(ch, ti);
    if (found < 0) return null;
    run = found === ti ? run + 1 : 0;
    score += 10 + run * 5 + (found === 0 || t[found - 1] === " " || t[found - 1] === "-" ? 15 : 0) - Math.min(found - ti, 10);
    ti = found + 1;
  }
  return score;
}

/** Filters and sorts `items` by best score over their searchable texts. */
export function fuzzyFilter<T>(items: readonly T[], query: string, texts: (item: T) => readonly string[]): T[] {
  if (query.trim() === "") return [...items];
  const scored: { item: T; score: number; index: number }[] = [];
  items.forEach((item, index) => {
    let best: number | null = null;
    for (const text of texts(item)) {
      const s = fuzzyScore(query, text);
      if (s !== null && (best === null || s > best)) best = s;
    }
    if (best !== null) scored.push({ item, score: best, index });
  });
  return scored.sort((a, b) => b.score - a.score || a.index - b.index).map((s) => s.item);
}
