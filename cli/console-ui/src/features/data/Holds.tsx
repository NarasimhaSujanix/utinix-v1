// What Utinix's own database holds: who may ask, what may be cited, and the answer keys the
// EX cases are checked against. Each part stands alone: one can be missing without the others.
import type { ReactNode } from "react";
import type { DataOverview } from "@/api/types";
import { num } from "@/lib/format";
import { Badge, Panel } from "@/ui";
import { when } from "./format";

function Figure({ label, value, note }: { label: string; value: number; note?: string }) {
  return (
    <div className="min-w-0">
      <dt className="eyebrow">{label}</dt>
      <dd className="tnum pt-0.5 text-lg font-semibold tracking-tight text-ink">{num(value)}</dd>
      {note !== undefined && <dd className="tnum text-xs text-ink-3">{note}</dd>}
    </div>
  );
}

function Part({ title, what, children }: { title: string; what: string; children: ReactNode }) {
  return (
    <section className="min-w-0 p-4">
      <h3 className="text-sm font-medium text-ink">{title}</h3>
      <p className="pb-3 text-xs text-ink-3">{what}</p>
      {children}
    </section>
  );
}

function Missing({ children }: { children: ReactNode }) {
  return <p className="text-sm text-ink-2">{children}</p>;
}

export function Holds({ data }: { data: DataOverview }) {
  const { identity, knowledge, answer_keys: keys } = data;
  const modified = keys.modified !== null ? when(keys.modified) : null;
  return (
    <Panel
      flush
      title="Utinix holds"
      hint="Its own dev database, apart from the three sources"
    >
      <div className="grid divide-y divide-line md:grid-cols-3 md:divide-x md:divide-y-0">
        <Part title="Identity" what="Who may ask, and the groups that decide what they see">
          {identity ? (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
              <Figure label="Users" value={identity.users} note={`${num(identity.active)} active`} />
              <Figure label="Groups" value={identity.groups} />
              <Figure label="Memberships" value={identity.memberships} />
            </dl>
          ) : (
            <Missing>
              Not available: the dev database is not answering, or staff have not been synced from
              HRMS yet.
            </Missing>
          )}
        </Part>
        <Part title="Knowledge" what="What an answer may quote today">
          {knowledge ? (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
              <Figure label="Documents" value={knowledge.documents} />
              <Figure label="Versions in force" value={knowledge.versions_in_force} />
              <Figure label="Chunks in force" value={knowledge.chunks_in_force} />
            </dl>
          ) : (
            <Missing>
              Not available: the dev database is not answering, or no document has been published
              yet.
            </Missing>
          )}
        </Part>
        <Part title="Answer keys" what="The expected answers the EX cases are checked against">
          {keys.present ? (
            <div className="space-y-3">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
                <Figure label="Cases" value={keys.cases.length} />
                <div className="min-w-0">
                  <dt className="eyebrow">Computed</dt>
                  <dd className="tnum pt-0.5 text-sm text-ink">
                    {modified ? (
                      <>
                        {modified.text}
                        {modified.age !== null && (
                          <span className="block text-xs text-ink-3">{modified.age}</span>
                        )}
                      </>
                    ) : (
                      <span className="text-ink-3">Time not known</span>
                    )}
                  </dd>
                </div>
              </dl>
              {keys.cases.length > 0 ? (
                <ul aria-label="Case ids" className="flex max-h-28 flex-wrap gap-1 overflow-y-auto">
                  {keys.cases.map((id) => (
                    <li key={id}>
                      <Badge className="mono">{id}</Badge>
                    </li>
                  ))}
                </ul>
              ) : (
                <Missing>The file is there but lists no case.</Missing>
              )}
            </div>
          ) : (
            <Missing>
              Not computed yet. "Recompute answer keys" writes them from the current data.
            </Missing>
          )}
        </Part>
      </div>
    </Panel>
  );
}
