/** Types of `generate-api-types.mjs` for the contract test (TypeScript strict). */
export declare const CONSOLE_ROOT: string;
export declare const REPOSITORY_ROOT: string;
export declare const OPENAPI_PATH: string;
export declare const OUTPUT_PATH: string;
/** Renders the TypeScript source for an OpenAPI document. */
export declare function render(document: Record<string, unknown>): Promise<string>;
/** Reads the committed OpenAPI document and renders the types. */
export declare function renderCurrent(): Promise<string>;
