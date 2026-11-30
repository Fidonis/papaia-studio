/**
 * Type-level access to the generated control-plane contract and a client that
 * only accepts operations the OpenAPI document declares.
 *
 * Why a typed call instead of string paths: with `cp.call("get",
 * "/api/v1/apps/{app_id}/launch", ...)` the path, the HTTP method, the path
 * and query parameters, the request body and the response type are all
 * checked against `generated/control-plane.ts`. Renaming a route or a field on
 * the server regenerates that file and turns every affected call site into a
 * compile error, instead of a screen that silently renders `undefined`.
 */
import type { components, paths } from "./generated/control-plane";
import type { ApiClient, Query } from "./http";

/** Every schema of the control-plane API by name (e.g. `Schemas["LaunchOut"]`). */
export type Schemas = components["schemas"];

export type HttpMethod = "get" | "post" | "put" | "patch" | "delete";

/** Paths of the public API (internal and SCIM routes are not for the console). */
export type ApiPath = Extract<keyof paths, `/api/v1/${string}`>;

/** Methods a path offers. */
export type MethodOf<P extends ApiPath> = {
  [M in HttpMethod]: undefined extends paths[P][M] ? never : M;
}[HttpMethod];

/** The operation object of `M P`. */
export type OperationOf<P extends ApiPath, M extends MethodOf<P>> = NonNullable<paths[P][M]>;

type JsonContent<R> = R extends { readonly content: { readonly "application/json": infer T } } ? T : undefined;

type SuccessOf<Responses> = Responses extends { readonly 200: infer R }
  ? JsonContent<R>
  : Responses extends { readonly 201: infer R }
    ? JsonContent<R>
    : Responses extends { readonly 202: infer R }
      ? JsonContent<R>
      : undefined;

/** Parsed JSON body of the success response (`undefined` for 204). */
export type ResponseOf<P extends ApiPath, M extends MethodOf<P>> = SuccessOf<OperationOf<P, M>["responses"]>;

type BodyContent<Op> = Op extends { readonly requestBody: { readonly content: { readonly "application/json": infer B } } }
  ? B
  : Op extends { readonly requestBody?: { readonly content: { readonly "application/json": infer B } } }
    ? B | undefined
    : undefined;

/** JSON request body (`undefined` when the operation takes none). */
export type BodyOf<P extends ApiPath, M extends MethodOf<P>> = BodyContent<OperationOf<P, M>>;

type ParametersOf<P extends ApiPath, M extends MethodOf<P>> = OperationOf<P, M>["parameters"];

/** Query parameters (all optional on the wire). */
export type QueryOf<P extends ApiPath, M extends MethodOf<P>> =
  ParametersOf<P, M> extends { readonly query?: infer Q } ? (undefined extends Q ? Exclude<Q, undefined> : Q) : never;

/** Path parameters. */
export type PathParamsOf<P extends ApiPath, M extends MethodOf<P>> =
  ParametersOf<P, M> extends { readonly path: infer A } ? A : never;

type IfDefined<K extends string, T> = [T] extends [never] ? object : [T] extends [undefined] ? object : Readonly<Record<K, T>>;
type IfOptional<K extends string, T> = [T] extends [never] ? object : Partial<Readonly<Record<K, T>>>;

/** Arguments of one call: required path parameters and body, optional query. */
export type CallArgs<P extends ApiPath, M extends MethodOf<P>> = IfDefined<"path", PathParamsOf<P, M>> &
  IfOptional<"query", QueryOf<P, M>> &
  (undefined extends BodyOf<P, M>
    ? IfOptional<"body", Exclude<BodyOf<P, M>, undefined>>
    : IfDefined<"body", BodyOf<P, M>>) & {
    readonly signal?: AbortSignal;
  };

const PREFIX = "/api/v1/";
const PARAMETER = /\{([A-Za-z0-9_]+)\}/gu;

/**
 * Fills a path template. Every value is percent-encoded so an identifier can
 * never add segments, a query or a `:action` suffix; a missing value throws
 * rather than producing a request to the wrong resource.
 */
export function fillPath(template: string, params: Readonly<Record<string, string | number>> = {}): string {
  return template.replace(PARAMETER, (_match, name: string) => {
    const value = params[name];
    if (value === undefined || value === "") {
      throw new TypeError(`missing path parameter ${name} for ${template}`);
    }
    return encodeURIComponent(String(value));
  });
}

/** Typed calls against the control-plane API (through the gateway at `/api/v1`). */
export class ControlPlane {
  constructor(private readonly client: ApiClient) {}

  /** Sends `M P` with checked parameters, body and response type. */
  call<P extends ApiPath, M extends MethodOf<P>>(method: M, template: P, args: CallArgs<P, M>): Promise<ResponseOf<P, M>> {
    const loose = args as {
      readonly path?: Readonly<Record<string, string | number>>;
      readonly query?: Query;
      readonly body?: unknown;
      readonly signal?: AbortSignal;
    };
    const relative = fillPath(template, loose.path).slice(PREFIX.length);
    return this.client.request<ResponseOf<P, M>>(method.toUpperCase(), relative, {
      ...(loose.query === undefined ? {} : { query: loose.query }),
      ...(loose.body === undefined ? {} : { body: loose.body }),
      ...(loose.signal === undefined ? {} : { signal: loose.signal }),
    });
  }

  /** Absolute URL of a GET the browser fetches itself (downloads). */
  url(template: ApiPath, args: { readonly path?: Readonly<Record<string, string>>; readonly query?: Query } = {}): string {
    return this.client.url(fillPath(template, args.path).slice(PREFIX.length), args.query);
  }
}
