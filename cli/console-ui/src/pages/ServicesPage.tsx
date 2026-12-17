// Services: the control room. Everything that listens on a port or runs in the background, by
// layer, with its state and the controls to start, stop, pause and restart it.
import { ExternalLink, ScrollText, SearchX } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { useOverview } from "@/api/hooks";
import type { LayerId, Overview, Service } from "@/api/types";
import { BulkActions } from "@/features/services/BulkActions";
import { FilterInput, IconLink, Segmented } from "@/features/services/fields";
import { LogDrawer } from "@/features/services/LogDrawer";
import { ServiceControls, ServiceState } from "@/features/services/ServiceControls";
import { gib, ms, uptime } from "@/lib/format";
import { LAYER_BY_ID, LAYERS } from "@/lib/layers";
import {
  Button,
  cn,
  Empty,
  ErrorNote,
  IconButton,
  Mono,
  Owner,
  PageHeader,
  Panel,
  Skeleton,
  Stat,
  Table,
  Td,
  Th,
  Tooltip,
} from "@/ui";

type Show = "all" | "required" | "up" | "down" | "paused";

const COLUMNS = 10;

function shows(service: Service, show: Show): boolean {
  switch (show) {
    case "all":
      return true;
    case "required":
      return service.required;
    case "up":
      return service.state === "up";
    case "down":
      return service.state === "down";
    case "paused":
      return service.state === "paused";
  }
}

function matches(service: Service, layerName: string, words: readonly string[]): boolean {
  if (words.length === 0) return true;
  const haystack = [
    service.name,
    service.id,
    service.what,
    service.kind,
    service.owner,
    layerName,
    service.port === null ? "" : String(service.port),
    service.start_command,
  ]
    .join(" ")
    .toLowerCase();
  return words.every((word) => haystack.includes(word));
}

const dash = <span className="text-ink-4">—</span>;

function Summary({ data }: { data: Overview }) {
  const { services, host } = data;
  const up = services.filter((service) => service.state === "up").length;
  const required = services.filter((service) => service.required);
  const requiredUp = required.filter((service) => service.state === "up").length;
  const paused = services.filter((service) => service.state === "paused").length;
  const measured = services.filter((service) => service.memory_gib !== null);
  const memory = measured.reduce((sum, service) => sum + (service.memory_gib ?? 0), 0);
  return (
    <Panel>
      <div className="grid grid-cols-2 gap-x-8 gap-y-5 lg:grid-cols-4">
        <Stat label="Up" value={up} unit={`of ${services.length}`} hint="Services answering now" />
        <Stat
          label="Required up"
          value={requiredUp}
          unit={`of ${required.length}`}
          hint={
            requiredUp === required.length
              ? "The answer path has all it needs"
              : `${required.length - requiredUp} the answer path needs ${required.length - requiredUp === 1 ? "is" : "are"} not up`
          }
          {...(requiredUp < required.length ? { tone: "down" as const } : {})}
        />
        <Stat
          label="Paused"
          value={paused}
          hint={paused === 0 ? "Nothing is frozen" : "Frozen: holding memory, answering nothing"}
          {...(paused > 0 ? { tone: "warn" as const } : {})}
        />
        <Stat
          label="Memory in use by services"
          value={gib(memory)}
          unit="GiB"
          hint={`${measured.length} of ${services.length} report it · host has ${gib(host.memory.available_gib)} GiB free`}
        />
      </div>
    </Panel>
  );
}

// Ten columns have to fit beside the rail on a laptop, so cells are a little tighter than the
// default and the Service column takes whatever is left, cutting long text instead of pushing
// the controls off the edge.
const CELL = "px-3!";

function ServiceRow({ service, onLog }: { service: Service; onLog: (service: Service) => void }) {
  // An optional service that is not running is the normal state of things: draw it quietly.
  const quiet = service.state === "down" && !service.required;
  const running = service.state === "up" || service.state === "paused";
  return (
    <tr className="transition-colors hover:bg-hover">
      <Td className={cn(CELL, "whitespace-nowrap")}>
        <ServiceState service={service} />
      </Td>
      <Td className={cn(CELL, "w-full max-w-0 py-2")}>
        <div
          title={`${service.name} (${service.id})`}
          className={cn("truncate font-medium", quiet ? "text-ink-2" : "text-ink")}
        >
          {service.name}
        </div>
        <div className="truncate text-xs text-ink-3" title={service.what}>
          {service.what}
        </div>
      </Td>
      <Td className={cn(CELL, "whitespace-nowrap")}>
        <div className={cn("text-xs", quiet ? "text-ink-3" : "text-ink-2")}>{service.kind}</div>
        <div className={cn("text-2xs", service.required ? "text-ink-3" : "text-ink-4")}>
          {service.required ? "required" : "optional"}
        </div>
      </Td>
      <Td className={cn(CELL, "tnum whitespace-nowrap")}>
        {service.port === null ? dash : <Mono>{service.port}</Mono>}
      </Td>
      <Td className={cn(CELL, "tnum text-right whitespace-nowrap text-ink-2")}>
        {service.state === "up" && service.latency_ms !== null ? ms(service.latency_ms) : dash}
      </Td>
      <Td className={cn(CELL, "tnum text-right whitespace-nowrap text-ink-2")}>
        {service.memory_gib === null ? (
          dash
        ) : (
          <>
            {gib(service.memory_gib)} <span className="text-ink-3">GiB</span>
          </>
        )}
      </Td>
      <Td className={cn(CELL, "tnum text-right whitespace-nowrap text-ink-2")}>
        {running && service.since !== null ? uptime(service.since) : dash}
      </Td>
      <Td className={CELL}>
        <Tooltip label={service.owner}>
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
            <Owner name={service.owner} compact />
            <span className="sr-only 2xl:hidden">{service.owner}</span>
            <span className="hidden text-ink-2 2xl:inline">{service.owner}</span>
          </span>
        </Tooltip>
      </Td>
      <Td className={cn(CELL, "max-w-40")}>
        <Tooltip label={<span className="mono">utinix {service.start_command}</span>}>
          <span className="mono block truncate text-xs text-ink-3">{service.start_command}</span>
        </Tooltip>
      </Td>
      <Td className={CELL}>
        <div className="flex items-center justify-end gap-0.5">
          <ServiceControls service={service} />
          <span aria-hidden className="mx-1 h-4 w-px shrink-0 bg-line" />
          {service.url === null ? (
            <span aria-hidden className="size-7 shrink-0" />
          ) : (
            <IconLink icon={ExternalLink} label={`Open ${service.name}`} href={service.url} />
          )}
          {service.log === null ? (
            <span aria-hidden className="size-7 shrink-0" />
          ) : (
            <IconButton
              icon={ScrollText}
              label={`Show the ${service.name} log`}
              onClick={() => {
                onLog(service);
              }}
            />
          )}
        </div>
      </Td>
    </tr>
  );
}

function LoadingTable() {
  return (
    <Panel flush>
      <div className="space-y-px" role="status" aria-label="Loading services">
        {[0, 1, 2, 3, 4, 5, 6, 7].map((index) => (
          <div key={index} className="flex h-12 items-center gap-6 border-b border-line px-4 last:border-b-0">
            <Skeleton className="h-3.5 w-14" />
            <Skeleton className="h-3.5 w-56" />
            <Skeleton className="h-3.5 w-16" />
            <span className="flex-1" />
            <Skeleton className="h-3.5 w-40" />
            <Skeleton className="h-3.5 w-24" />
          </div>
        ))}
      </div>
    </Panel>
  );
}

export default function ServicesPage() {
  const overview = useOverview();
  const [show, setShow] = useState<Show>("all");
  const [filter, setFilter] = useState("");
  const [logFor, setLogFor] = useState<Service | null>(null);

  const data = overview.data;
  const layerNames = useMemo(() => {
    const names = new Map<LayerId, string>();
    for (const layer of data?.layers ?? []) names.set(layer.id, layer.name);
    return names;
  }, [data]);

  const groups = useMemo(() => {
    const services = data?.services ?? [];
    const words = filter.toLowerCase().split(/\s+/).filter((word) => word !== "");
    return LAYERS.map((layer) => {
      const name = layerNames.get(layer.id) ?? layer.short;
      const all = services.filter((service) => service.layer === layer.id);
      return {
        layer,
        name,
        total: all.length,
        up: all.filter((service) => service.state === "up").length,
        rows: all.filter((service) => shows(service, show) && matches(service, name, words)),
      };
    }).filter((group) => group.rows.length > 0);
  }, [data, filter, layerNames, show]);

  const services = data?.services ?? [];
  // Counts appear on the filter once there is something to count.
  const count = (which: Show) =>
    data ? { count: services.filter((service) => shows(service, which)).length } : {};
  const shown = groups.reduce((sum, group) => sum + group.rows.length, 0);
  const narrowed = show !== "all" || filter.trim() !== "";

  return (
    <div>
      <PageHeader
        title="Services"
        subtitle="Everything that runs on this machine for Utinix, by layer. Each control runs a utinix command; its output appears in the dock."
        actions={<BulkActions />}
      />
      <div className="space-y-5">

      {overview.isError && (
        <ErrorNote error={overview.error} what={data ? "fresh service state (showing the last known)" : "the services"} />
      )}

      {data ? <Summary data={data} /> : overview.isPending && (
        <Panel>
          <div className="grid grid-cols-2 gap-x-8 gap-y-5 lg:grid-cols-4" aria-hidden>
            {[0, 1, 2, 3].map((index) => (
              <div key={index} className="space-y-2">
                <Skeleton className="h-3 w-20" />
                <Skeleton className="h-7 w-24" />
                <Skeleton className="h-3 w-40" />
              </div>
            ))}
          </div>
        </Panel>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Segmented<Show>
          label="Which services to show"
          value={show}
          onChange={setShow}
          options={[
            { id: "all", label: "All", ...count("all") },
            { id: "required", label: "Required", ...count("required") },
            { id: "up", label: "Up", ...count("up") },
            { id: "down", label: "Down", ...count("down") },
            { id: "paused", label: "Paused", ...count("paused") },
          ]}
        />
        <FilterInput
          value={filter}
          onChange={setFilter}
          label="Filter services"
          placeholder="Filter by name, layer, owner or port"
          className="w-72"
        />
        {data && narrowed && (
          <span className="tnum text-xs text-ink-3">
            {shown} of {services.length} shown
          </span>
        )}
      </div>

      {!data ? (
        overview.isPending && <LoadingTable />
      ) : services.length === 0 ? (
        <Panel>
          <Empty title="No services">The console API lists nothing that runs on this machine.</Empty>
        </Panel>
      ) : groups.length === 0 ? (
        <Panel>
          <Empty icon={SearchX} title="No service matches">
            <p>
              Nothing is {show === "all" ? "listed" : show}
              {filter.trim() !== "" && ` with “${filter.trim()}” in its name, layer, owner or port`}.
            </p>
            <div className="pt-3">
              <Button
                size="sm"
                onClick={() => {
                  setShow("all");
                  setFilter("");
                }}
              >
                Show all services
              </Button>
            </div>
          </Empty>
        </Panel>
      ) : (
        <Panel flush className="overflow-hidden">
          <Table className="min-w-[66rem]">
            <thead>
              <tr>
                <Th className={CELL}>State</Th>
                <Th className={CELL}>Service</Th>
                <Th className={CELL}>Kind</Th>
                <Th className={CELL}>Port</Th>
                <Th className={cn(CELL, "text-right")}>Latency</Th>
                <Th className={cn(CELL, "text-right")}>Memory</Th>
                <Th className={cn(CELL, "text-right")}>Uptime</Th>
                <Th className={CELL}>Owner</Th>
                <Th className={CELL}>Start command</Th>
                <Th className={cn(CELL, "text-right")}>Controls</Th>
              </tr>
            </thead>
            {groups.map((group) => {
              const Icon = LAYER_BY_ID[group.layer.id].icon;
              return (
                <tbody key={group.layer.id} className="last:[&>tr:last-child>td]:border-b-0">
                  <tr>
                    <th
                      colSpan={COLUMNS}
                      scope="rowgroup"
                      className="h-9 border-b border-line bg-bg px-3 text-left font-normal"
                    >
                      <div className="flex items-center gap-2.5">
                        <Icon className="size-4 shrink-0 text-ink-3" strokeWidth={1.75} aria-hidden />
                        <Link
                          to={`/layers/${group.layer.id}`}
                          className="text-sm font-medium text-ink underline-offset-4 hover:underline"
                        >
                          {group.name}
                        </Link>
                        <span className="tnum text-xs text-ink-3">
                          {group.up} of {group.total} up
                        </span>
                      </div>
                    </th>
                  </tr>
                  {group.rows.map((service) => (
                    <ServiceRow key={service.id} service={service} onLog={setLogFor} />
                  ))}
                </tbody>
              );
            })}
          </Table>
        </Panel>
      )}

      </div>

      <LogDrawer
        service={logFor}
        onClose={() => {
          setLogFor(null);
        }}
      />
    </div>
  );
}
