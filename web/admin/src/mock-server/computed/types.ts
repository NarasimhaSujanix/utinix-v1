// A computed mock endpoint answers from the shared demo model (../model) instead of a fixed
// JSON file, so a change made on one page shows on every page that reads the same data.

export interface Ctx {
  params: Record<string, string>;
  body: unknown;
  query: URLSearchParams;
}

/** Thrown to answer with an RFC 9457 problem instead of data. */
export class Problem extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    detail: string,
  ) {
    super(detail);
  }
}

export type Computed = (ctx: Ctx) => unknown;

/** Reads a JSON body as a plain object; anything else is a 422. */
export function bodyOf<T extends object>(ctx: Ctx): Partial<T> {
  if (typeof ctx.body !== "object" || ctx.body === null || Array.isArray(ctx.body)) {
    throw new Problem(422, "invalid_body", "The request body must be a JSON object.");
  }
  return ctx.body;
}

/** URL-safe id from a display name ("O&M-Div2" → "o-m-div2"). */
export const slug = (name: string): string =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
