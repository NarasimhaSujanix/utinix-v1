// A text file shown as it is written: mono, numbered lines, long lines scroll sideways. YAML
// gets the quietest possible tinting (keys bright, comments and punctuation dim), no colour.
import type { ReactNode } from "react";

const COMMENT = /^\s*#/;
// Indent and list dashes, then a key, then the colon that ends it.
const KEY = /^(\s*(?:-\s+)*)([^\s#:'"-][^:#]*?|"[^"]*"|'[^']*')(:)(\s.*|)$/;

function yamlLine(line: string): ReactNode {
  if (COMMENT.test(line)) return <span className="text-ink-3">{line}</span>;
  const match = KEY.exec(line);
  if (match === null) return <span className="text-ink-2">{line}</span>;
  const [, lead = "", key = "", colon = "", value = ""] = match;
  return (
    <>
      <span className="text-ink-4">{lead}</span>
      <span className="text-ink">{key}</span>
      <span className="text-ink-4">{colon}</span>
      <span className="text-ink-2">{value}</span>
    </>
  );
}

export function Source({
  text,
  label,
  yaml = false,
}: {
  text: string;
  /** Names the scrolling region for screen readers: the file's path. */
  label: string;
  yaml?: boolean;
}) {
  const lines = text.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n");
  const gutter = `${String(lines.length).length + 2}ch`;
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      className="mono overflow-x-auto py-3 text-xs leading-5"
    >
      <div className="min-w-max">
        {lines.map((line, index) => (
          // Lines have no identity beyond their position, and the list is never reordered.
          <div key={index} className="flex">
            <span
              aria-hidden
              style={{ minWidth: gutter }}
              className="tnum sticky left-0 box-content shrink-0 bg-surface pr-4 pl-4 text-right text-ink-4 select-none"
            >
              {index + 1}
            </span>
            <span className="pr-6 whitespace-pre">
              {yaml ? yamlLine(line) : <span className="text-ink-2">{line}</span>}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
