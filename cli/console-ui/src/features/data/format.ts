// Small helpers for the Data page: sizes, timestamps that may not parse, and table lookups.
import type { SourceDatabase } from "@/api/types";
import { ago, dateTime, num } from "@/lib/format";

/** A timestamp the server took from a database: shown as it is if it is not a date. */
export function when(value: string): { text: string; age: string | null } {
  return Number.isNaN(Date.parse(value))
    ? { text: value, age: null }
    : { text: dateTime(value), age: ago(value) };
}

export function size(megabytes: number): { value: string; unit: string } {
  return megabytes >= 1024
    ? { value: (megabytes / 1024).toFixed(1), unit: "GiB" }
    : { value: num(Math.round(megabytes)), unit: "MB" };
}

/** "billing.consumers" -> ["billing", "consumers"]; a bare name has no schema. */
export function splitTable(name: string): { schema: string; table: string } {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? { schema: "", table: name } : { schema: name.slice(0, dot), table: name.slice(dot + 1) };
}

/** Rows in the first table of `database` whose name is one of `names`, whatever its schema.
 * null when the database is down or has no such table. */
export function rowsOf(
  sources: readonly SourceDatabase[],
  database: SourceDatabase["name"],
  names: readonly string[],
): number | null {
  const source = sources.find((entry) => entry.name === database);
  if (!source?.up) return null;
  for (const name of names) {
    const hit = source.tables.find((table) => splitTable(table.name).table === name);
    if (hit) return hit.rows;
  }
  return null;
}
