// Plain-language labels for Read Quality (admin.yaml ReadQuality*).
import { isSettled, type IngestionState } from "../../api/live/ingestions";
import type { ReadConcern, ReadKind, ReadProblem, ReadQualityDocument } from "../../api/live/readQuality";

/** `failed` is waiting too: the worker tries again by itself, and refuses to read it twice at once. */
export const underWay = (state: IngestionState): boolean => !isSettled(state) || state === "failed";

/** The figures are of an earlier job than the newest one, which may be of another file. */
export const isEarlierReading = (d: ReadQualityDocument): boolean =>
  d.reading !== undefined && d.reading.job_id !== d.job.job_id;

// The file name first: a scan has no title of its own, and several can be "Untitled document".
// Not beside an earlier job's figures: they are not that file's.
export const titleOf = (d: ReadQualityDocument): string =>
  (isEarlierReading(d) ? d.title ?? d.file_name : d.file_name ?? d.title) ?? "Unnamed file";

export const standing = (d: ReadQualityDocument): string => {
  const other = isEarlierReading(d) ? d.file_name && `Latest file: ${d.file_name}` : d.file_name && d.title;
  return [d.in_force ? `Version ${String(d.version_no ?? 1)} in force` : "Not searchable", other].filter(Boolean).join(" · ");
};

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
    const ranges = pageRanges(pages);
    const where = pages.length === 0 ? "In this file" : `${/[,–]/.test(ranges) ? "Pages" : "Page"} ${ranges}`;
    return [{ problem, where: pages.length > 0 && pages.length < found.length ? `${where}, and pictures` : where }];
  });
}
