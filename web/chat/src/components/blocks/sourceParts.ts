// A cited passage is the source document's own text, often a markdown table or list ("| Leave
// type | Regular staff |", "- First 50 units"). This splits it into paragraphs, lists and tables
// so it can be drawn as such; nothing is ever parsed as HTML (MR-37).

export type SourcePart =
  | { kind: "paragraph"; text: string }
  | { kind: "heading"; text: string }
  | { kind: "list"; ordered: boolean; items: string[] }
  | { kind: "table"; head: string[] | null; rows: string[][] };

const RULE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;
const BULLET = /^\s*[-*+•]\s+(.*)$/;
const NUMBERED = /^\s*\d{1,3}[.)]\s+(.*)$/;
const HEADING = /^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/;

// A table row: starts with a pipe, or has at least one " | " between two non-empty cells (a
// quote often starts mid-table, so a row like "14 April 2026 | Ambedkar Jayanti" has no pipes
// at its ends).
const isRow = (line: string): boolean => /^\s*\|/.test(line) || / \| /.test(line);

const cells = (line: string): string[] =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

export function sourceParts(text: string): SourcePart[] {
  const parts: SourcePart[] = [];
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (!line.trim()) {
      i += 1;
      continue;
    }
    if (isRow(line) || RULE.test(line)) {
      const run: string[] = [];
      while (i < lines.length && (isRow(lines[i] ?? "") || RULE.test(lines[i] ?? ""))) {
        run.push(lines[i] ?? "");
        i += 1;
      }
      const ruleAt = run.findIndex((l) => RULE.test(l));
      const rows = run.filter((l) => !RULE.test(l)).map(cells);
      const head = ruleAt === 1 && rows.length > 0 ? (rows.shift() ?? null) : null;
      if (rows.length > 0 || head) parts.push({ kind: "table", head, rows });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      parts.push({ kind: "heading", text: heading[1] ?? "" });
      i += 1;
      continue;
    }
    if (BULLET.test(line) || NUMBERED.test(line)) {
      const ordered = !BULLET.test(line);
      const items: string[] = [];
      while (i < lines.length) {
        const m = (ordered ? NUMBERED : BULLET).exec(lines[i] ?? "");
        if (!m) break;
        items.push((m[1] ?? "").trim());
        i += 1;
      }
      parts.push({ kind: "list", ordered, items });
      continue;
    }
    const para: string[] = [];
    while (i < lines.length) {
      const l = lines[i] ?? "";
      if (!l.trim() || isRow(l) || RULE.test(l) || HEADING.test(l) || BULLET.test(l) || NUMBERED.test(l)) break;
      para.push(l.trim());
      i += 1;
    }
    parts.push({ kind: "paragraph", text: para.join(" ") });
  }
  return parts;
}
