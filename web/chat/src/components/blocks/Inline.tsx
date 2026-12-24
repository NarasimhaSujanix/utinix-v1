import type React from "react";
import { Fragment } from "react";
import CiteButton from "./CiteButton";
import type { BlockCtx } from "./types";

// Inline text for blocks. The only markup channel is `**bold**`, `` `code` `` and `[cite ref=N]`;
// everything else is plain text, so model-supplied HTML can never reach the DOM.
const TOKEN = /(\*\*[^*]+\*\*|`[^`]+`|\[cite ref=\d+\])/g;

interface Props {
  text: string;
  ctx?: BlockCtx | undefined;
  /** Colour for **bold** runs (table cells highlight flagged values in the primary colour). */
  boldColor?: string;
}

// Render text that may still contain `[cite ref=N]`. Used for the inside of a `**bold**`
// slice so a citation nested in bold reaches `CiteButton` instead of showing as literal
// `[cite ref=1]` (Lourdu, closed #215 review). Code stays verbatim: a citation inside a
// code snippet is vanishingly rare and false positives are worse than a literal token.
const CITE_ONLY = /(\[cite ref=\d+\])/g;
const withCites = (text: string, ctx: BlockCtx | undefined): React.ReactNode =>
  ctx === undefined
    ? text
    : text.split(CITE_ONLY).map((part, j) => {
        const cite = /^\[cite ref=(\d+)\]$/.exec(part);
        return cite !== null ? (
          <CiteButton key={j} refN={Number(cite[1])} ctx={ctx} />
        ) : (
          <Fragment key={j}>{part}</Fragment>
        );
      });

const Inline = ({ text, ctx, boldColor }: Props): JSX.Element => (
  <>
    {text.split(TOKEN).map((part, i) => {
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
        return (
          <b key={i} style={boldColor !== undefined ? { color: boldColor } : undefined}>
            {withCites(part.slice(2, -2), ctx)}
          </b>
        );
      }
      if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
        return (
          <code key={i} style={{ fontFamily: "var(--font-mono, ui-monospace, monospace)", fontSize: "0.92em", background: "var(--color-bg2)", borderRadius: 4, padding: "0 4px" }}>
            {part.slice(1, -1)}
          </code>
        );
      }
      const cite = /^\[cite ref=(\d+)\]$/.exec(part);
      if (cite !== null && ctx !== undefined) return <CiteButton key={i} refN={Number(cite[1])} ctx={ctx} />;
      return <Fragment key={i}>{part}</Fragment>;
    })}
  </>
);

export default Inline;
