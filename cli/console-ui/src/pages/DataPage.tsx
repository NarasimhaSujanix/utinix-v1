// The synthetic sources Utinix reads from and what Utinix itself holds. Counts, sizes and
// timestamps only: this page never shows a row.
import { Info } from "lucide-react";
import { useData, useOverview } from "@/api/hooks";
import type { DataOverview } from "@/api/types";
import { rowsOf } from "@/features/data/format";
import { Holds } from "@/features/data/Holds";
import { FEED_SERVICE, LiveFeed } from "@/features/data/LiveFeed";
import { SOURCES, SourcePanel } from "@/features/data/SourcePanel";
import { ServiceControls, ServiceState } from "@/features/services/ServiceControls";
import { compact, num } from "@/lib/format";
import { ErrorNote, PageHeader, Panel, Skeleton, Stat } from "@/ui";

const SOURCES_DB = "bedrock.sources-db";

/** A count for the stats row: short above a lakh, with the exact figure underneath. */
function Count({ label, value, missing, hint }: { label: string; value: number | null; missing: string; hint?: string }) {
  if (value === null) return <Stat label={label} value={<span className="text-ink-4">—</span>} hint={missing} />;
  const short = value >= 100_000;
  return (
    <Stat
      label={label}
      value={short ? compact(value) : num(value)}
      hint={short ? `${num(value)}${hint !== undefined ? ` · ${hint}` : ""}` : (hint ?? " ")}
    />
  );
}

function Stats({ data }: { data: DataOverview }) {
  const { sources, knowledge, requests } = data;
  return (
    <Panel>
      <div className="grid grid-cols-2 gap-x-6 gap-y-5 md:grid-cols-3 xl:grid-cols-6">
        <Count
          label="Consumers"
          value={rowsOf(sources, "billing", ["consumers", "consumer"])}
          missing="Billing is not answering"
          hint="in billing"
        />
        <Count
          label="Staff"
          value={rowsOf(sources, "hrms", ["employee", "employees", "staff"])}
          missing="HRMS is not answering"
          hint="in HRMS"
        />
        <Count
          label="Readings"
          value={rowsOf(sources, "trueread", ["readings", "reading"])}
          missing="TrueRead is not answering"
          hint="in TrueRead"
        />
        <Count
          label="Bills"
          value={rowsOf(sources, "billing", ["bills", "bill"])}
          missing="Billing is not answering"
          hint="in billing"
        />
        <Count
          label="Documents in force"
          value={knowledge?.versions_in_force ?? null}
          missing="The dev database is not answering"
          {...(knowledge ? { hint: `of ${num(knowledge.documents)} documents` } : {})}
        />
        <Count
          label="Requests, last hour"
          value={requests?.last_hour ?? null}
          missing="No gateway log to read"
          {...(requests ? { hint: `${num(requests.last_day)} in the last day` } : {})}
        />
      </div>
    </Panel>
  );
}

export default function DataPage() {
  const data = useData();
  const overview = useOverview();
  const services = overview.data?.services;
  const feed = services?.find((service) => service.id === FEED_SERVICE);
  const sourcesDb = services?.find((service) => service.id === SOURCES_DB);

  return (
    <>
      <PageHeader
        title="Data"
        subtitle="The three synthetic source systems Utinix reads from, and what Utinix itself holds. Counts only: no row is shown here."
      />

      <div className="space-y-4">
        <p className="flex items-start gap-2.5 rounded-lg border border-line px-4 py-2.5 text-sm text-ink-2">
          <Info className="mt-0.5 size-4 shrink-0 text-ink-3" strokeWidth={1.75} aria-hidden />
          <span>
            <span className="font-medium text-ink">Every person and consumer here is invented.</span>{" "}
            Names, addresses, meters, bills and staff records are generated from a seed for a made-up
            utility in Odisha. No real record is in any of these databases.
          </span>
        </p>

        {data.isError && <ErrorNote error={data.error} what="the data overview" />}

        {data.data ? (
          <Stats data={data.data} />
        ) : (
          !data.isError && (
            <Panel>
              <div className="grid grid-cols-2 gap-x-6 gap-y-5 md:grid-cols-3 xl:grid-cols-6" role="status" aria-label="Loading the counts">
                {Array.from({ length: 6 }, (_unused, index) => (
                  <Skeleton key={index} className="h-16" />
                ))}
              </div>
            </Panel>
          )
        )}

        <section aria-labelledby="sources-heading" className="space-y-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-2">
            <h2 id="sources-heading" className="text-sm font-medium text-ink">
              Source databases
            </h2>
            <span className="text-xs text-ink-3">
              One Postgres on port 15433. Row counts are Postgres estimates.
            </span>
            {sourcesDb && (
              <span className="ml-auto flex items-center gap-3 text-sm">
                <ServiceState service={sourcesDb} />
                <ServiceControls service={sourcesDb} />
              </span>
            )}
          </div>
          <div className="grid items-start gap-4 xl:grid-cols-3">
            {SOURCES.map((entry) =>
              data.data ? (
                <SourcePanel
                  key={entry.name}
                  title={entry.title}
                  holds={entry.holds}
                  source={data.data.sources.find((source) => source.name === entry.name)}
                />
              ) : (
                <Panel key={entry.name} title={entry.title} hint={entry.holds}>
                  {data.isError ? (
                    <p className="text-sm text-ink-2">Not known: the data overview did not load.</p>
                  ) : (
                    <div className="space-y-2" role="status" aria-label={`Loading ${entry.title}`}>
                      <Skeleton className="h-9 w-full" />
                      {Array.from({ length: 6 }, (_unused, index) => (
                        <Skeleton key={index} className="h-4 w-full" />
                      ))}
                    </div>
                  )}
                </Panel>
              ),
            )}
          </div>
        </section>

        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <LiveFeed live={data.data?.live} service={feed} />
          {data.data ? (
            <Holds data={data.data} />
          ) : (
            <Panel title="Utinix holds" hint="Its own dev database, apart from the three sources">
              {data.isError ? (
                <p className="text-sm text-ink-2">Not known: the data overview did not load.</p>
              ) : (
                <div className="grid gap-4 md:grid-cols-3" role="status" aria-label="Loading what Utinix holds">
                  <Skeleton className="h-28" />
                  <Skeleton className="h-28" />
                  <Skeleton className="h-28" />
                </div>
              )}
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}
