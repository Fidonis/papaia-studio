/** Types of `kit-assets.mjs` for the console tests (TypeScript strict). */
export interface KitLock {
  readonly version: string;
  readonly wheel: string;
  readonly sha256: string;
}
/** Version, wheel path and sha256 of the wheel in kit.lock. */
export declare function readKitLock(repo?: string, lockText?: string): KitLock;
/** Copies the assets of the locked wheel to `<out>/<version>/`. */
export declare function copyKitAssets(options?: { readonly repo?: string; readonly out?: string; readonly lockText?: string }): {
  readonly version: string;
  readonly files: readonly string[];
};
