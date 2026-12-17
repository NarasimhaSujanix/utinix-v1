// Log text, prepared for the screen: colour codes removed, lines given stable keys, the level
// words and the filter's matches found. Pure functions; the components only draw the result.

export interface LogLine {
  key: string;
  text: string;
}

export interface Segment {
  text: string;
  kind: "plain" | "down" | "warn" | "match";
}

/** The most lines ever drawn at once. A tail is at most 1,000; following adds to it up to this. */
export const MAX_LINES = 5000;

const ANSI = new RegExp(`${String.fromCharCode(27)}\\[[0-9;?]*[ -/]*[@-~]`, "g");
// A level is the upper-case word in a plain log line, the value of `level=` in logfmt (Pulse),
// or the value of "level" in a JSON line (the API). Only the word itself is marked, and a
// lower-case "error" elsewhere is not a level: every uvicorn line names the logger uvicorn.error.
const LEVEL =
  /\b(?:ERROR|CRITICAL|FATAL|PANIC|WARN(?:ING)?|Traceback)\b|\blevel=(?:error|critical|fatal|panic|warn(?:ing)?)\b|(?<="(?:level|levelname|severity)":\s?")(?:error|critical|fatal|panic|warn(?:ing)?)(?=")/g;

export function stripAnsi(text: string): string {
  return text.includes("\u001b") ? text.replace(ANSI, "") : text;
}

/** Give each line a key that survives the tail moving: its text plus which repeat of that text
 * it is. A line that was on screen keeps its row when older lines scroll off the top. */
export function keyed(lines: readonly string[]): LogLine[] {
  const seen = new Map<string, number>();
  return lines.map((raw) => {
    const text = stripAnsi(raw);
    const nth = seen.get(text) ?? 0;
    seen.set(text, nth + 1);
    return { key: `${nth}:${text}`, text };
  });
}

export interface Prepared {
  rows: LogLine[]; // what to draw, oldest first
  total: number; // lines before the filter
  matching: number; // lines containing the filter text (equal to total when there is none)
}

export function prepare(lines: readonly string[], needle: string, onlyMatches: boolean): Prepared {
  const all = keyed(lines.length > MAX_LINES ? lines.slice(-MAX_LINES) : lines);
  const wanted = needle.trim().toLowerCase();
  if (wanted === "") return { rows: all, total: all.length, matching: all.length };
  const hits = all.filter((line) => line.text.toLowerCase().includes(wanted));
  return { rows: onlyMatches ? hits : all, total: all.length, matching: hits.length };
}

function levels(text: string, out: Segment[]): void {
  let last = 0;
  for (const match of text.matchAll(LEVEL)) {
    const word = match[0];
    if (match.index > last) out.push({ text: text.slice(last, match.index), kind: "plain" });
    out.push({ text: word, kind: /warn/i.test(word) ? "warn" : "down" });
    last = match.index + word.length;
  }
  if (last < text.length) out.push({ text: text.slice(last), kind: "plain" });
}

/** Split a line into plain text, level words and the places the filter text occurs. */
export function segments(text: string, needle: string): Segment[] {
  const out: Segment[] = [];
  const wanted = needle.trim().toLowerCase();
  if (wanted === "") {
    levels(text, out);
    return out;
  }
  const lower = text.toLowerCase();
  let last = 0;
  let at = lower.indexOf(wanted);
  while (at >= 0) {
    if (at > last) levels(text.slice(last, at), out);
    out.push({ text: text.slice(at, at + wanted.length), kind: "match" });
    last = at + wanted.length;
    at = lower.indexOf(wanted, last);
  }
  if (last < text.length) levels(text.slice(last), out);
  return out;
}

/** A file size in the unit that keeps it to three figures. */
export function bytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(value < 10 * 1024 ? 1 : 0)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(value < 10 * 1024 ** 2 ? 1 : 0)} MB`;
  return `${(value / 1024 ** 3).toFixed(1)} GB`;
}
