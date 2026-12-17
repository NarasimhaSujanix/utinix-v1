// One synthetic source database: whether it answers, how far it is loaded, and its tables by
// row count. Counts are Postgres estimates; no row is ever read.
import { useState, type ReactNode } from "react";
import type { SourceDatabase } from "@/api/types";
import { num } from "@/lib/format";
import { Button, Panel, StatusDot } from "@/ui";
import { size, splitTable, when } from "./format";

export const SOURCES: readonly { name: SourceDatabase["name"]; title: string; holds: string }[] = [
  { name: "hrms", title: "HRMS", holds: "Staff, offices, grades and leave" },
  { name: "billing", title: "Billing", holds: "Consumers, meters, bills, payments and complaints" },
  { name: "trueread", title: "TrueRead", holds: "Meter readings from the field app, routes and checks" },
];

const TOP = 12;

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="eyebrow">{label}</dt>
      <dd className="tnum pt-0.5 text-sm text-ink">{children}</dd>
    </div>
  );
}

function Tables({ source, title }: { source: SourceDatabase; title: string }) {
  const [all, setAll] = useState(false);
  const tables = [...source.tables].sort((a, b) => b.rows - a.rows);
  const shown = all ? tables : tables.slice(0, TOP);
  const largest = tables[0]?.rows ?? 0;
  const total = tables.reduce((sum, table) => sum + table.rows, 0);
  const listId = `tables-${source.name}`;
  if (tables.length === 0) {
    return (
      <p className="border-t border-line px-4 py-3 text-sm text-ink-2">
        It answers but reports no table. <span className="mono text-xs">utinix synth up</span> builds
        them.
      </p>
    );
  }
  return (
    <div className="border-t border-line">
      <div className="flex items-baseline justify-between px-4 pt-3 pb-1.5">
        <h3 className="eyebrow">
          {tables.length === 1 ? "1 table" : `${tables.length} tables`}, largest first
        </h3>
        <span className="tnum text-xs text-ink-3">{num(total)} rows</span>
      </div>
      <ul id={listId} aria-label={`${title} tables by row count`} className="px-4 pb-2">
        {shown.map((entry) => {
          const { schema, table } = splitTable(entry.name);
          const width = largest > 0 ? (entry.rows / largest) * 100 : 0;
          return (
            <li
              key={entry.name}
              className="grid h-7 grid-cols-[minmax(0,1fr)_4.5rem_5.5rem] items-center gap-3"
            >
              <span className="mono truncate text-xs" title={entry.name}>
                {schema !== "" && <span className="text-ink-3">{schema}.</span>}
                <span className="text-ink">{table}</span>
              </span>
              <span aria-hidden className="h-1 rounded-full bg-line">
                <span
                  className="block h-full rounded-full bg-ink-2"
                  style={{ width: `${width}%`, minWidth: entry.rows > 0 ? 1 : 0 }}
                />
              </span>
              <span className="tnum text-right text-xs text-ink-2">{num(entry.rows)}</span>
            </li>
          );
        })}
      </ul>
      {tables.length > TOP && (
        <div className="border-t border-line px-2 py-1.5">
          <Button
            size="sm"
            variant="ghost"
            aria-expanded={all}
            aria-controls={listId}
            onClick={() => {
              setAll(!all);
            }}
          >
            {all ? `Show the largest ${TOP}` : `Show all ${tables.length}`}
          </Button>
        </div>
      )}
    </div>
  );
}

export function SourcePanel({
  title,
  holds,
  source,
}: {
  title: string;
  holds: string;
  /** undefined: the server did not report this database at all. */
  source: SourceDatabase | undefined;
}) {
  const loaded = source?.loaded_until != null ? when(source.loaded_until) : null;
  const bytes = source?.size_mb != null ? size(source.size_mb) : null;
  return (
    <Panel
      flush
      title={
        <span className="flex items-center gap-2">
          <StatusDot tone={source?.up === true ? "up" : source ? "down" : "off"} />
          {title}
        </span>
      }
      hint={holds}
      actions={
        source?.up === true ? (
          <span className="text-xs text-ink-2">Up</span>
        ) : (
          <span className={source ? "text-xs font-medium text-down" : "text-xs text-ink-3"}>
            {source ? "Down" : "Not reported"}
          </span>
        )
      }
    >
      {source?.up !== true ? (
        <p className="px-4 py-4 text-sm text-ink-2">
          {source
            ? "Not answering: the sources database is stopped, paused or not built yet."
            : "The console did not report this database."}{" "}
          <span className="mono text-xs">utinix synth up</span> starts and builds all three.
        </p>
      ) : (
        <>
          <dl className="grid grid-cols-3 gap-4 px-4 py-3">
            <Fact label="Loaded until">
              {loaded ? (
                <>
                  {loaded.text}
                  {loaded.age !== null && <span className="block text-xs text-ink-3">{loaded.age}</span>}
                </>
              ) : (
                <span className="text-ink-3">Not recorded</span>
              )}
            </Fact>
            <Fact label="Size">
              {bytes ? (
                <>
                  {bytes.value} <span className="text-xs text-ink-3">{bytes.unit}</span>
                </>
              ) : (
                <span className="text-ink-3">—</span>
              )}
            </Fact>
            <Fact label="Masked views">
              {num(source.views)}
              <span className="block text-xs text-ink-3">what Utinix may read</span>
            </Fact>
          </dl>
          <Tables source={source} title={title} />
        </>
      )}
    </Panel>
  );
}
