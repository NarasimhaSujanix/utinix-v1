// Every admin API call is declared once with defineEndpoint. The declaration carries what the
// backend teams need (layer, method, path, request and response types, the page that uses it) and
// is the input to the API catalogue (pnpm docs:api) and to the mock server.
import { apiFetch, buildPath, type Method, type QueryParams } from "./client";

/** Backend layer that owns an endpoint (scopes in AGENTS.md). */
export type Layer =
  | "keystone" | "shield" | "conduit" | "cortex" | "forge" | "weave" | "vault" | "lens"
  | "relay" | "proof" | "pulse" | "bedrock" | "converse-admin";

export type EndpointKind =
  | "list"     // GET a collection: { items: Row[] }
  | "get"      // GET one page or resource view
  | "update"   // PATCH settings or one row: partial body, returns the updated object
  | "action";  // POST a command: returns ActionResult

export interface EndpointMeta {
  /** Stable id, `<section>.<name>`. */
  id: string;
  method: Method;
  /** Path with `{param}` placeholders. */
  path: string;
  layer: Layer;
  kind: EndpointKind;
  summary: string;
  /** TypeScript type names, resolved in src/api/types for the catalogue. */
  response: string;
  request?: string;
  pathParams?: string[];
  query?: string[];
  /** Mock file under src/mocks answering this endpoint while the backend is not built. */
  mock?: string;
  /** Console routes that call this endpoint. */
  usedBy: string[];
}

/** An endpoint with its types attached: P = path params, B = request body, R = response. */
export interface Endpoint<R, B = undefined, P extends Record<string, string> = Record<string, never>> extends EndpointMeta {
  readonly _types?: { response: R; body: B; params: P };
}

export function defineEndpoint<R, B = undefined, P extends Record<string, string> = Record<string, never>>(meta: EndpointMeta): Endpoint<R, B, P> {
  return meta;
}

export function callEndpoint<R, B, P extends Record<string, string>>(
  ep: Endpoint<R, B, P>,
  args: { params?: P; body?: B; query?: QueryParams } = {},
): Promise<R> {
  return apiFetch<R>(ep.method, buildPath(ep.path, args.params ?? {}), {
    ...(args.query ? { query: args.query } : {}),
    ...(args.body !== undefined ? { body: args.body } : {}),
  });
}
