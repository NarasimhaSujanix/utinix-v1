// The specification page of one layer: what it is for, who owns it, what it runs, the functions
// it offers other layers, its written spec, its code and its history.
import { ArrowLeft, ArrowRight, ChevronRight } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";
import { useLayer, useOverview } from "@/api/hooks";
import type { LayerDetail, LayerSummary } from "@/api/types";
import { CodeTab, HistoryTab } from "@/features/layers/CodeTab";
import { FunctionsTab } from "@/features/layers/FunctionsTab";
import { OverviewTab } from "@/features/layers/OverviewTab";
import { BuildBadge, layerHref, Owners, RunLabel } from "@/features/layers/parts";
import { SpecTab } from "@/features/layers/SpecTab";
import { LAYERS, type LayerMeta } from "@/lib/layers";
import { Empty, ErrorNote, Mono, PageHeader, Panel, Skeleton, TabPanel, Tabs } from "@/ui";

const TAB_IDS = ["overview", "functions", "spec", "code", "history"] as const;
type TabId = (typeof TAB_IDS)[number];

/** Where the layer's README lives, so links inside it resolve and it can open in Specs. */
function readmePathOf(layer: LayerDetail): string {
  const listed = layer.docs.find((doc) => doc.kind === "readme");
  if (listed) return listed.path;
  const folder = layer.code.paths.find((path) => !path.includes("{")) ?? "";
  return `${folder.replace(/\/+$/, "")}/README.md`.replace(/^\//, "");
}

function Header({
  meta,
  index,
  layer,
}: {
  meta: LayerMeta;
  index: number;
  layer: LayerSummary | undefined;
}) {
  return (
    <>
      <PageHeader
        eyebrow={
          <nav aria-label="Breadcrumb" className="flex items-center gap-1">
            <Link to="/layers" className="transition-colors hover:text-ink">
              Layers
            </Link>
            <ChevronRight className="size-3" strokeWidth={1.75} aria-hidden />
            <span className="tnum">
              {index + 1} of {LAYERS.length} on the path
            </span>
          </nav>
        }
        title={
          <span className="flex items-center gap-3">
            <span className="inline-flex size-8 shrink-0 items-center justify-center rounded-md border border-line bg-surface">
              <meta.icon className="size-4 text-ink-2" strokeWidth={1.75} aria-hidden />
            </span>
            {layer?.name ?? meta.short}
          </span>
        }
        subtitle={layer ? layer.purpose : undefined}
        actions={
          layer && (
            <span className="flex items-center gap-3 text-sm">
              <RunLabel run={layer.run} />
              {layer.required > 0 && (
                <span className="tnum text-ink-3">
                  {layer.up}/{layer.required} services
                </span>
              )}
              <BuildBadge build={layer.build} />
            </span>
          )
        }
      />
      {layer ? (
        <dl className="flex flex-wrap gap-x-12 gap-y-3 border-t border-line py-4">
          <div>
            <dt className="eyebrow pb-1.5">{layer.owners.length === 1 ? "Owner" : "Owners"}</dt>
            <dd>
              <Owners names={layer.owners} />
            </dd>
          </div>
          <div>
            <dt className="eyebrow pb-1.5">Code owners team</dt>
            <dd className="flex h-5 items-center">
              {layer.team !== "" ? <Mono>{layer.team}</Mono> : <span className="text-ink-4">None</span>}
            </dd>
          </div>
          <div className="min-w-0 flex-1">
            <dt className="eyebrow pb-1.5">Folders it owns</dt>
            <dd className="flex min-h-5 flex-wrap items-center gap-x-4 gap-y-1">
              {layer.code.paths.length === 0 ? (
                <span className="text-ink-4">None yet</span>
              ) : (
                layer.code.paths.map((path) => <Mono key={path}>{path}</Mono>)
              )}
            </dd>
          </div>
        </dl>
      ) : (
        <div className="border-t border-line py-4">
          <Skeleton className="h-10 w-2/3" />
        </div>
      )}
    </>
  );
}

function Neighbours({ index, names }: { index: number; names: ReadonlyMap<string, string> }) {
  const previous = LAYERS[index - 1];
  const next = LAYERS[index + 1];
  const tile =
    "group flex min-w-0 flex-col gap-0.5 rounded-lg border border-line px-4 py-3 transition-colors hover:border-line-strong hover:bg-hover";
  return (
    <nav aria-label="Neighbouring layers" className="grid grid-cols-2 gap-4 pt-8">
      {previous ? (
        <Link to={layerHref(previous.id)} className={tile}>
          <span className="eyebrow flex items-center gap-1.5">
            <ArrowLeft className="size-3.5" strokeWidth={1.75} aria-hidden />
            Previous on the path
          </span>
          <span className="flex items-center gap-2 text-sm font-medium text-ink">
            <previous.icon className="size-4 text-ink-2" strokeWidth={1.75} aria-hidden />
            {names.get(previous.id) ?? previous.short}
          </span>
        </Link>
      ) : (
        <span />
      )}
      {next ? (
        <Link to={layerHref(next.id)} className={`${tile} items-end text-right`}>
          <span className="eyebrow flex items-center gap-1.5">
            Next on the path
            <ArrowRight className="size-3.5" strokeWidth={1.75} aria-hidden />
          </span>
          <span className="flex items-center gap-2 text-sm font-medium text-ink">
            {names.get(next.id) ?? next.short}
            <next.icon className="size-4 text-ink-2" strokeWidth={1.75} aria-hidden />
          </span>
        </Link>
      ) : (
        <span />
      )}
    </nav>
  );
}

function TabsLoading() {
  return (
    <div className="grid grid-cols-3 gap-4" aria-busy="true" aria-label="Loading the layer">
      <Panel className="col-span-2">
        <div className="space-y-3">
          <Skeleton className="h-4 w-1/2" />
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-4 w-2/5" />
          <Skeleton className="h-4 w-3/5" />
        </div>
      </Panel>
      <Panel>
        <div className="space-y-3">
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-4 w-1/2" />
        </div>
      </Panel>
    </div>
  );
}

export default function LayerDetailPage() {
  const { id } = useParams();
  const index = LAYERS.findIndex((layer) => layer.id === id);
  const meta = LAYERS[index];
  const overview = useOverview();
  const detail = useLayer(meta?.id);
  const [params, setParams] = useSearchParams();

  if (meta === undefined) {
    return (
      <Empty title="No such layer">
        <span className="mono">{id}</span> is not one of the 12 layers.{" "}
        <Link to="/layers" className="text-ink underline decoration-line-strong underline-offset-2">
          See all layers
        </Link>
      </Empty>
    );
  }

  const wanted = params.get("tab");
  const tab: TabId = TAB_IDS.find((entry) => entry === wanted) ?? "overview";
  const layer = detail.data;
  // The overview is polled every 5 s, so its run state is fresher than the detail's.
  const live = overview.data?.layers.find((entry) => entry.id === meta.id);
  const head: LayerSummary | undefined = live ?? layer;
  const services = overview.data?.services.filter(
    (service) => service.layer === meta.id || layer?.services.includes(service.id) === true,
  );
  const names = new Map(overview.data?.layers.map((entry) => [entry.id, entry.name]));
  const readmePath = layer ? readmePathOf(layer) : "";

  return (
    <>
      <Header meta={meta} index={index} layer={head} />
      <Tabs
        value={tab}
        onChange={(value) => {
          setParams(value === "overview" ? {} : { tab: value }, { replace: true });
        }}
        tabs={[
          { id: "overview", label: "Overview" },
          { id: "functions", label: "Functions", ...(layer ? { count: layer.ports.length } : {}) },
          { id: "spec", label: "Spec" },
          { id: "code", label: "Code", ...(layer ? { count: layer.code.files } : {}) },
          { id: "history", label: "History", ...(layer ? { count: layer.commits.length } : {}) },
        ]}
      >
        <div className="pt-5">
          {layer === undefined ? (
            detail.error !== null ? (
              <ErrorNote error={detail.error} what={`the ${head?.name ?? meta.short} layer`} />
            ) : (
              <TabsLoading />
            )
          ) : (
            <>
              <TabPanel value="overview">
                <OverviewTab
                  layer={layer}
                  services={services}
                  servicesError={overview.error}
                  readmePath={readmePath}
                />
              </TabPanel>
              <TabPanel value="functions">
                <FunctionsTab layer={layer} />
              </TabPanel>
              <TabPanel value="spec">
                <SpecTab layer={layer} readmePath={readmePath} />
              </TabPanel>
              <TabPanel value="code">
                <CodeTab layer={layer} />
              </TabPanel>
              <TabPanel value="history">
                <HistoryTab layer={layer} />
              </TabPanel>
            </>
          )}
        </div>
      </Tabs>
      <Neighbours index={index} names={names} />
    </>
  );
}
