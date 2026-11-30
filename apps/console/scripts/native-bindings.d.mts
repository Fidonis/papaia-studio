/** Types of `native-bindings.mjs` for the console tests (TypeScript strict). */
export interface Platform {
  readonly os: string;
  readonly cpu: string;
  readonly libc?: "glibc" | "musl" | undefined;
}
/** os, cpu and (on Linux) libc of this process, in npm's names. */
export declare function currentPlatform(): Platform;
/** Whether a lockfile entry with os/cpu/libc fields installs on `platform`. */
export declare function platformMatches(
  meta: { readonly os?: readonly string[]; readonly cpu?: readonly string[]; readonly libc?: readonly string[] },
  platform: Platform,
): boolean;
/** What is missing for `platform` in the tree at `root`, one line per problem (empty: all present). */
export declare function missingBindings(root: string, platform?: Platform): string[];
