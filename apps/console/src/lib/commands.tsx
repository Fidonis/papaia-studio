/**
 * Command registry for the command palette (Ctrl/Cmd+K).
 *
 * The shell registers navigation and global actions; a feature page can add
 * its own commands while it is mounted with `useRegisterCommands`. Commands
 * only offer what the user could reach anyway: they never bypass navigation
 * filtering or server-side checks.
 */
import { createContext, type ReactNode, useCallback, useContext, useEffect, useId, useMemo, useState } from "react";

import type { IconName } from "../components/icons/lucide";

export interface Command {
  readonly id: string;
  readonly label: string;
  /** Group heading, e.g. "Navigation" or "Actions". */
  readonly group: string;
  readonly icon?: IconName;
  /** Extra search terms (synonyms, other language). */
  readonly keywords?: readonly string[];
  readonly shortcut?: string;
  /** A count shown next to the label, e.g. the open tasks of "Meine Aufgaben"; `label` is its spoken text. */
  readonly count?: { readonly value: number; readonly label: string };
  /** Router path to open. */
  readonly to?: string;
  readonly run?: () => void;
}

interface CommandContextValue {
  readonly commands: readonly Command[];
  readonly register: (source: string, commands: readonly Command[]) => void;
  readonly unregister: (source: string) => void;
  readonly open: boolean;
  readonly setOpen: (open: boolean) => void;
}

const CommandContext = createContext<CommandContextValue | undefined>(undefined);

export function CommandProvider({ children }: { readonly children: ReactNode }): ReactNode {
  const [sources, setSources] = useState<ReadonlyMap<string, readonly Command[]>>(new Map());
  const [open, setOpen] = useState(false);
  const register = useCallback((source: string, commands: readonly Command[]) => {
    setSources((prev) => new Map(prev).set(source, commands));
  }, []);
  const unregister = useCallback((source: string) => {
    setSources((prev) => {
      const next = new Map(prev);
      next.delete(source);
      return next;
    });
  }, []);
  const commands = useMemo(() => [...sources.values()].flat(), [sources]);
  const value = useMemo(() => ({ commands, register, unregister, open, setOpen }), [commands, register, unregister, open]);
  return <CommandContext.Provider value={value}>{children}</CommandContext.Provider>;
}

export function useCommands(): CommandContextValue {
  const value = useContext(CommandContext);
  if (value === undefined) throw new Error("useCommands must be used inside <CommandProvider>");
  return value;
}

/** Registers commands while the calling component is mounted. Pass a memoised array. */
export function useRegisterCommands(commands: readonly Command[]): void {
  const source = useId();
  const ctx = useContext(CommandContext);
  const register = ctx?.register;
  const unregister = ctx?.unregister;
  useEffect(() => {
    if (register === undefined || unregister === undefined) return undefined;
    register(source, commands);
    return () => {
      unregister(source);
    };
  }, [source, commands, register, unregister]);
}
