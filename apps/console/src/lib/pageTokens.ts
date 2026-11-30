/**
 * Page-token pagination state (spec §8: opaque `page_token` /
 * `next_page_token`). Tokens are forward-only, so going back replays the
 * token of the previous page from a stack. Changing the filter or sort must
 * call `reset()`: a token is only valid for the query that produced it.
 */
import { useCallback, useMemo, useState } from "react";

export interface PageTokenState {
  /** Token to send for the current page; `undefined` for the first page. */
  readonly token: string | undefined;
  /** 1-based number of the current page. */
  readonly page: number;
  readonly hasPrevious: boolean;
  readonly next: (nextPageToken: string) => void;
  readonly previous: () => void;
  readonly reset: () => void;
}

export function usePageTokens(): PageTokenState {
  const [stack, setStack] = useState<readonly (string | undefined)[]>([undefined]);
  const next = useCallback((token: string) => {
    setStack((s) => [...s, token]);
  }, []);
  const previous = useCallback(() => {
    setStack((s) => (s.length > 1 ? s.slice(0, -1) : s));
  }, []);
  const reset = useCallback(() => {
    setStack([undefined]);
  }, []);
  return useMemo(
    () => ({ token: stack[stack.length - 1], page: stack.length, hasPrevious: stack.length > 1, next, previous, reset }),
    [stack, next, previous, reset],
  );
}
