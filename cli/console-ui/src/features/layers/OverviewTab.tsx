// A layer's Overview tab: what runs, what it must never break, who reviews it and what it reads.
import { Link } from "react-router";
import type { LayerDetail, Service } from "@/api/types";
import { ServiceControls, ServiceState } from "@/features/services/ServiceControls";
import { gib, ms, uptime } from "@/lib/format";
import { docHref, Markdown } from "@/ui/Markdown";
import {
  Badge,
  Empty,
  ErrorNote,
  Mono,
  Panel,
  rowClass,
  Skeleton,
  StatusDot,
  Table,
  Td,
  Th,
} from "@/ui";
import { Owners } from "./parts";

const NONE = <span className="text-ink-4">—</span>;
const TEXT_LINK =
  "text-ink underline decoration-line-strong underline-offset-2 transition-colors hover:decoration-ink";

function Services({
  layer,
  services,
  error,
}: {
  layer: LayerDetail;
  /** Undefined while the overview is loading. */
  services: readonly Service[] | undefined;
  error: unknown;
}) {
  const required = services?.filter((service) => service.required).length ?? 0;
  return (
    <Panel
      flush
      title="Services"
      hint={
        services === undefined || services.length === 0
          ? "What this layer runs"
          : `${services.length} registered, ${required} required by the answer path`
      }
    >
      {services === undefined ? (
        <div className="p-4">
          {error === null || error === undefined ? (
            <div className="space-y-3" aria-busy="true" aria-label="Loading services">
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ) : (
            <ErrorNote error={error} what="the state of this layer's services" />
          )}
        </div>
      ) : services.length === 0 ? (
        <Empty
          title={
            layer.run === "library"
              ? "No process of its own"
              : layer.run === "not_built"
                ? "Nothing to run yet"
                : "No services registered"
          }
        >
          {layer.run === "library"
            ? "This layer is a library. Its code runs inside the API process, so it is up when the API is up."
            : layer.run === "not_built"
              ? "Services appear here once the layer has code that listens on a port or runs in the background."
              : "The console knows of no service that belongs to this layer."}
        </Empty>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Service</Th>
              <Th>State</Th>
              <Th className="text-right">Port</Th>
              <Th className="text-right">Latency</Th>
              <Th className="text-right">Memory</Th>
              <Th className="text-right">Up for</Th>
              <Th>
                <span className="sr-only">Controls</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {services.map((service) => (
              <tr key={service.id} className={rowClass}>
                <Td className="w-full max-w-0 py-2">
                  <span className="flex items-center gap-2">
                    <span className="truncate font-medium text-ink">{service.name}</span>
                    {!service.required && <Badge tone="ghost">optional</Badge>}
                  </span>
                  <span className="block truncate text-xs text-ink-3" title={service.what}>
                    {service.what}
                  </span>
                </Td>
                <Td>
                  <ServiceState service={service} />
                </Td>
                <Td className="mono tnum text-right text-xs text-ink-2">{service.port ?? NONE}</Td>
                <Td className="tnum text-right whitespace-nowrap text-ink-2">
                  {service.latency_ms === null ? NONE : ms(service.latency_ms)}
                </Td>
                <Td className="tnum text-right whitespace-nowrap text-ink-2">
                  {service.memory_gib === null ? NONE : `${gib(service.memory_gib)} GiB`}
                </Td>
                <Td className="tnum text-right whitespace-nowrap text-ink-2">
                  {service.since === null || service.state !== "up" ? NONE : uptime(service.since)}
                </Td>
                <Td>
                  <div className="flex justify-end">
                    <ServiceControls service={service} />
                  </div>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}

function Invariants({ layer }: { layer: LayerDetail }) {
  const text = new Map(layer.invariant_texts.map((invariant) => [invariant.id, invariant.text]));
  const ids = [...new Set([...layer.invariants, ...text.keys()])];
  return (
    <Panel
      flush
      title="Invariants it enforces"
      hint="A failing invariant test blocks merge in every phase"
      actions={
        <Link to="/specs" className={`${TEXT_LINK} text-xs`}>
          All invariants
        </Link>
      }
    >
      {ids.length === 0 ? (
        <Empty title="No invariant is assigned here">
          This layer is not the enforcement point of any of I-1 to I-11. It still must not break them.
        </Empty>
      ) : (
        <ul>
          {ids.map((id) => (
            <li key={id} className="flex gap-3 border-b border-line px-4 py-2.5 last:border-b-0">
              <Badge className="mono mt-px">{id}</Badge>
              <span className="text-sm text-ink-2">
                {text.get(id) ?? <span className="text-ink-4">Text not provided by the console API.</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function PathList({ paths, empty }: { paths: readonly string[]; empty: string }) {
  if (paths.length === 0) return <p className="text-sm text-ink-3">{empty}</p>;
  return (
    <ul className="space-y-1">
      {paths.map((path) => (
        <li key={path} className="truncate" title={path}>
          <Mono>{path}</Mono>
        </li>
      ))}
    </ul>
  );
}

function NotStarted({ layer, readmePath }: { layer: LayerDetail; readmePath: string }) {
  return (
    <>
      <div className="rounded-lg border border-dashed border-line-strong px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-medium text-ink">
          <StatusDot tone="off" />
          Not started
        </div>
        <p className="max-w-2xl pt-1 text-sm text-ink-2">
          There is no code for this layer in the repo yet, so nothing runs and nothing is tested.{" "}
          {layer.owners.length > 0
            ? `${layer.owners.join(" and ")} ${layer.owners.length === 1 ? "owns" : "own"} it.`
            : "It has no named owner."}{" "}
          {layer.readme !== ""
            ? "Its planned scope, from the layer's README, is below."
            : "It has no README either, so its scope is not written down."}
        </p>
      </div>
      {layer.readme !== "" && (
        <Panel title="Planned scope" hint={<Mono>{readmePath}</Mono>}>
          <Markdown text={layer.readme} basePath={readmePath} className="max-w-3xl" />
        </Panel>
      )}
    </>
  );
}

export function OverviewTab({
  layer,
  services,
  servicesError,
  readmePath,
}: {
  layer: LayerDetail;
  services: readonly Service[] | undefined;
  servicesError: unknown;
  readmePath: string;
}) {
  return (
    <div className="grid grid-cols-3 items-start gap-4">
      <div className="col-span-2 min-w-0 space-y-4">
        {layer.build === "stub" && <NotStarted layer={layer} readmePath={readmePath} />}
        <Services layer={layer} services={services} error={servicesError} />
        <Invariants layer={layer} />
      </div>
      <div className="min-w-0 space-y-4">
        <Panel title="Who reviews what">
          <dl className="space-y-4">
            <div>
              <dt className="eyebrow pb-1.5">Changes here are reviewed by</dt>
              <dd className="space-y-1.5">
                <Owners names={layer.owners} />
                {layer.team !== "" && (
                  <div className="truncate" title={layer.team}>
                    <Mono>{layer.team}</Mono>
                  </div>
                )}
              </dd>
            </div>
            <div>
              <dt className="eyebrow pb-1.5">Required reviewer for</dt>
              <dd>
                <PathList paths={layer.reviewers_for} empty="Not a required reviewer anywhere yet." />
              </dd>
            </div>
          </dl>
        </Panel>
        <Panel title="Environment" hint="Variable names only. Values are never shown.">
          <PathList paths={layer.env} empty="Reads no environment variables." />
        </Panel>
        <Panel title="Contracts" hint="Edit the contract first, regenerate, then implement">
          {layer.contracts.length === 0 ? (
            <p className="text-sm text-ink-3">Owns or reviews no contract.</p>
          ) : (
            <ul className="space-y-1">
              {layer.contracts.map((path) => (
                <li key={path} className="truncate" title={path}>
                  <Link to={docHref(path)} className={`${TEXT_LINK} mono text-xs`}>
                    {path}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
