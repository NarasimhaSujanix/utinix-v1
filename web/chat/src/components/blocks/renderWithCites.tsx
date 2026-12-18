import { Fragment } from "react";
import CiteButton from "./CiteButton";
import type { BlockCtx } from "./types";

/** `[cite ref=N]`: the token blocks use. */
export const CITE_TOKEN = /\[cite ref=(\d+)\]/g;
/** `[N]`: how a grounded answer from Weave marks its citations in plain text. */
export const PLAIN_REF = /\[(\d+)\]/g;

// Splits server text on citation markers and returns a React tree. No HTML injection ever: the
// markers are the only markup channel. A marker with no known source stays plain text.
export function renderWithCites(text: string, ctx: BlockCtx, pattern: RegExp = CITE_TOKEN): JSX.Element[] {
  const parts: JSX.Element[] = [];
  const re = new RegExp(pattern.source, "g");
  let last = 0;
  let m: RegExpExecArray | null;
  let idx = 0;
  while ((m = re.exec(text)) !== null) {
    const refN = Number(m[1] ?? "0");
    if (pattern === PLAIN_REF && ctx.citationsById[refN] === undefined) continue;
    if (m.index > last) {
      parts.push(<Fragment key={`t-${String(idx)}`}>{text.slice(last, m.index)}</Fragment>);
      idx += 1;
    }
    parts.push(<CiteButton key={`c-${String(idx)}`} refN={refN} ctx={ctx} />);
    idx += 1;
    last = m.index + m[0].length;
  }
  if (last < text.length) {
    parts.push(<Fragment key={`t-${String(idx)}`}>{text.slice(last)}</Fragment>);
  }
  return parts;
}
