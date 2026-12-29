// Read Quality in words (chat.yaml KnowledgeDoc). The figure is how sure the readers were, not a
// measured accuracy, so people are told what to compare with the original file.
import type { KnowledgeProblem } from "services/api/types";
import type { KnowledgeDocItem } from "services/api/knowledge";

const PROBLEM: Record<KnowledgeProblem, string> = {
  not_read: "Could not be read",
  script_not_read: "Script not supported",
  unsure: "Hard to read",
  table_numbers: "Table numbers uncertain",
  table_unchecked: "Table not double-checked",
  picture_not_read: "Picture not read",
};

/** [9, 3, 4, 5] → "pages 3–5, 9". */
const pagesText = (pages: number[]): string => {
  const runs: [number, number][] = [];
  for (const page of [...new Set(pages)].sort((a, b) => a - b)) {
    const last = runs.at(-1);
    if (last !== undefined && page === last[1] + 1) last[1] = page;
    else runs.push([page, page]);
  }
  const text = runs.map(([a, b]) => (a === b ? String(a) : `${String(a)}–${String(b)}`)).join(", ");
  return `${/[,–]/.test(text) ? "pages" : "page"} ${text}`;
};

/** What to compare with the original file, or undefined when there is nothing to say. */
export const toLookAt = (d: KnowledgeDocItem): string | undefined => {
  if (d.status === "processing" || d.checked === true) return undefined;
  if (d.concerns !== undefined) {
    const concerns = d.concerns;
    const said = (Object.keys(PROBLEM) as KnowledgeProblem[]).flatMap((problem) => {
      const found = concerns.filter((c) => c.problem === problem);
      if (found.length === 0) return [];
      const pages = found.flatMap((c) => (c.page === undefined ? [] : [c.page]));
      return [pages.length === 0 ? `${PROBLEM[problem]}.` : `${PROBLEM[problem]}: ${pagesText(pages)}.`];
    });
    return said.length === 0 ? undefined : said.join(" ");
  }
  // The mock data has a figure and a note instead.
  const poor = d.quality !== undefined && d.quality < 95;
  const noted = d.status === "live" && d.reason?.startsWith("p") === true;
  return poor || noted ? (d.reason ?? "Some pages hard to read") : undefined;
};

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });

/** The day a file came into force, in India. The mock data's words ("Today") stay as they are. */
export const effectiveText = (at: string | undefined): string => {
  if (at === undefined) return "";
  return /^\d{4}-\d{2}-\d{2}T/.test(at) ? DAY.format(new Date(at)) : at;
};
