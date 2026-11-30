/** Keyboard key or shortcut, e.g. <Kbd>Ctrl K</Kbd>. Each space-separated part renders as one key. */
import type { ReactNode } from "react";

export function Kbd({ children }: { readonly children: string }): ReactNode {
  const parts = children.split(" ").filter((p) => p !== "");
  return (
    <kbd className="kbd">
      {parts.map((p, i) => (
        <kbd key={`${p}-${String(i)}`} className="kbd__key">
          {p}
        </kbd>
      ))}
    </kbd>
  );
}
