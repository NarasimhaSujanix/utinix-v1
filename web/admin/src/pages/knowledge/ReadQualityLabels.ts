// Plain-language labels for Read Quality (admin.yaml ReadQuality*).
import type { ReadConcern, ReadKind, ReadProblem } from "../../api/live/readQuality";

export const kindLabel: Record<ReadKind, string> = {
  typed: "Typed PDF",
  scanned: "Scan or photo",
  spreadsheet: "Spreadsheet",
  document: "Document",
};

export const problemLabel: Record<ReadProblem, { label: string; help: string }> = {
  not_read: { label: "Could not be read", help: "Nothing on these pages can be searched. Upload a clearer scan." },
  script_not_read: { label: "Script not supported", help: "These pages use a writing system the reader does not know." },
  unsure: { label: "Hard to read", help: "Handwriting or a poor scan. Compare these pages with the original." },
  table_numbers: { label: "Table numbers differ", help: "Two readers saw different numbers. Check them before relying on this table." },
  table_unchecked: { label: "Table not double-checked", help: "Only one reader saw this table. Compare its numbers with the original." },
  picture_not_read: { label: "Picture not read", help: "Text inside a picture on these pages cannot be searched." },
};

/** [3, 5, 6, 7] → "3, 5–7". */
export function pageRanges(pages: number[]): string {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  const runs: [number, number][] = [];
  for (const page of sorted) {
    const last = runs.at(-1);
    if (last && page === last[1] + 1) last[1] = page;
    else runs.push([page, page]);
  }
  return runs.map(([a, b]) => (a === b ? String(a) : `${String(a)}–${String(b)}`)).join(", ");
}

/** One entry per problem, in the order of `problemLabel`, with where it is. */
export function byProblem(concerns: ReadConcern[]): { problem: ReadProblem; where: string }[] {
  return (Object.keys(problemLabel) as ReadProblem[]).flatMap((problem) => {
    const found = concerns.filter((c) => c.problem === problem);
    if (found.length === 0) return [];
    const pages = found.flatMap((c) => (c.page === undefined ? [] : [c.page]));
    if (pages.length === 0) return [{ problem, where: "In this file" }];
    const ranges = pageRanges(pages);
    return [{ problem, where: `${/[,–]/.test(ranges) ? "Pages" : "Page"} ${ranges}` }];
  });
}
