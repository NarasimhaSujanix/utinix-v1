// Every layer in one table, in the order a question travels through them: who owns it, whether
// it runs, how much of it exists and what it is responsible for.
import { Check, Minus } from "lucide-react";
import type { MouseEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useOverview, useSpecs } from "@/api/hooks";
import type { LayerSummary } from "@/api/types";
import {
  BuildBadge,
  inPathOrder,
  InvariantBadges,
  layerHref,
  layerMeta,
  Owners,
  RunLabel,
} from "@/features/layers/parts";
import { Segmented } from "@/features/layers/Segmented";
import { ago, dateTime, num } from "@/lib/format";
import { LAYERS } from "@/lib/layers";
import { cn, Empty, ErrorNote, PageHeader, Panel, rowClass, Skeleton, Table, Td, Th, Tooltip } from "@/ui";

type Filter = "all" | "running" | "built" | "not-built";

const FILTERS: readonly { id: Filter; label: string; test: (layer: LayerSummary) => boolean }[] = [
  { id: "all", label: "All", test: () => true },
  // Has a process of its own that answers, fully or in part.
  { id: "running", label: "Running", test: (layer) => layer.run === "up" || layer.run === "degraded" },
  { id: "built", label: "Built", test: (layer) => layer.build === "built" },
  // Everything short of built: partly built and not started.
  { id: "not-built", label: "Not built", test: (layer) => layer.build !== "built" },
];

/** A yes or no shown by shape: a tick or a dash. */
function Mark({ present, label }: { present: boolean; label: string }) {
  const Icon = present ? Check : Minus;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 text-xs whitespace-nowrap",
        present ? "text-ink-2" : "text-ink-4",
      )}
    >
      <Icon className="size-3.5" strokeWidth={1.75} aria-hidden />
      {label}
      <span className="sr-only">{present ? "present" : "missing"}</span>
    </span>
  );
}

/** Columns that only fit on a wide window. Everything they show is also on the layer's page. */
const WIDE = "hidden min-[1360px]:table-cell";
const WIDER = "hidden min-[1600px]:table-cell";

function Row({
  layer,
  invariantTexts,
}: {
  layer: LayerSummary;
  invariantTexts: ReadonlyMap<string, string> | undefined;
}) {
  const navigate = useNavigate();
  const meta = layerMeta(layer.id);
  const quiet = layer.run === "not_built";
  const commit = layer.last_commit;
  const short = layer.required > 0 && layer.up < layer.required;
  const soleOwner = layer.owners.length === 1;

  function open(event: MouseEvent<HTMLTableRowElement>) {
    // The name is a real link: let it handle its own click, and do not navigate twice.
    if (event.target instanceof Element && event.target.closest("a, button") !== null) return;
    void navigate(layerHref(layer.id));
  }

  return (
    <tr onClick={open} className={cn(rowClass, "cursor-pointer has-[a:focus-visible]:bg-hover")}>
      <Td className="w-full max-w-0 py-2">
        <Link to={layerHref(layer.id)} className="flex min-w-0 items-start gap-2.5">
          <meta.icon
            className={cn("mt-0.5 size-4 shrink-0", quiet ? "text-ink-3" : "text-ink-2")}
            strokeWidth={1.75}
            aria-hidden
          />
          <span className="min-w-0">
            <span className={cn("block truncate font-medium", quiet ? "text-ink-2" : "text-ink")}>
              {layer.name}
            </span>
            <span className="block truncate text-xs text-ink-3" title={layer.purpose}>
              {layer.purpose}
            </span>
          </span>
        </Link>
      </Td>
      <Td>
        {soleOwner && (
          <span className="hidden min-[1600px]:inline">
            <Owners names={layer.owners} />
          </span>
        )}
        <span className={cn(soleOwner && "min-[1600px]:hidden")}>
          <Owners names={layer.owners} compact />
        </span>
      </Td>
      <Td>
        <RunLabel run={layer.run} />
      </Td>
      <Td>
        <BuildBadge build={layer.build} />
      </Td>
      <Td className={cn("tnum text-right", short ? "text-down" : "text-ink-2")}>
        {layer.required > 0 ? (
          `${layer.up}/${layer.required}`
        ) : (
          <span className="text-ink-4">—</span>
        )}
      </Td>
      <Td className={cn(WIDER, "tnum text-right text-ink-2")}>{num(layer.code.files)}</Td>
      <Td className={cn("tnum text-right", layer.code.lines === 0 ? "text-ink-4" : "text-ink-2")}>
        {num(layer.code.lines)}
      </Td>
      <Td className={cn("tnum text-right", layer.code.tests === 0 ? "text-ink-4" : "text-ink-2")}>
        {num(layer.code.tests)}
      </Td>
      <Td className={WIDER}>
        <span className="flex items-center gap-3">
          <Mark present={layer.code.has_ports} label="ports" />
          <Mark present={layer.code.has_fakes} label="fakes" />
        </span>
      </Td>
      <Td>
        <InvariantBadges
          ids={layer.invariants}
          max={2}
          {...(invariantTexts ? { texts: invariantTexts } : {})}
        />
      </Td>
      <Td className={WIDE}>
        {commit === null ? (
          <span className="whitespace-nowrap text-ink-4">No commits</span>
        ) : (
          <Tooltip
            label={
              <>
                <span className="mono">{commit.sha}</span> by {commit.author}, {dateTime(commit.date)}
                <br />
                {commit.subject}
              </>
            }
          >
            <span className="flex items-baseline gap-2">
              <span className="max-w-44 truncate text-ink-2">{commit.subject}</span>
              <span className="tnum shrink-0 text-xs whitespace-nowrap text-ink-3">
                {ago(commit.date)}
              </span>
            </span>
          </Tooltip>
        )}
      </Td>
    </tr>
  );
}

function LoadingRows() {
  return (
    <div className="space-y-px p-4" aria-busy="true" aria-label="Loading the layers">
      {LAYERS.map((layer) => (
        <div key={layer.id} className="flex h-13 items-center gap-6">
          <Skeleton className="h-4 w-36" />
          <Skeleton className="h-4 flex-1" />
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-4 w-40" />
        </div>
      ))}
    </div>
  );
}

export default function LayersPage() {
  const { data, error, isPending } = useOverview();
  const specs = useSpecs();
  const [params, setParams] = useSearchParams();

  const wanted = params.get("show");
  const filter = FILTERS.find((entry) => entry.id === wanted) ?? FILTERS[0];
  const layers = data ? inPathOrder(data.layers) : [];
  const shown = filter ? layers.filter(filter.test) : layers;
  const invariantTexts = specs.data
    ? new Map(specs.data.invariants.map((invariant) => [invariant.id, invariant.text]))
    : undefined;

  return (
    <>
      <PageHeader
        title="Layers"
        subtitle="Each layer in the order a question travels through it. Select a row for the layer's functions, spec, code and history."
        actions={
          <Segmented
            label="Filter layers"
            value={filter?.id ?? "all"}
            onChange={(id) => {
              setParams(id === "all" ? {} : { show: id }, { replace: true });
            }}
            options={FILTERS.map((entry) => ({
              id: entry.id,
              label: entry.label,
              ...(data ? { count: layers.filter(entry.test).length } : {}),
            }))}
          />
        }
      />
      {error !== null && (
        <div className="pb-4">
          <ErrorNote
            error={error}
            what={data ? "the latest state (showing the last answer)" : "the layers"}
          />
        </div>
      )}
      {data ? (
        <Panel flush>
          {shown.length === 0 ? (
            <Empty title="No layer matches this filter">
              {layers.length === 0
                ? "The console API returned no layers."
                : `None of the ${layers.length} layers is in this state right now.`}
            </Empty>
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>Layer and purpose</Th>
                  <Th>Owners</Th>
                  <Th>Running</Th>
                  <Th>Build</Th>
                  <Th className="text-right">Services</Th>
                  <Th className={cn(WIDER, "text-right")}>Files</Th>
                  <Th className="text-right">Lines</Th>
                  <Th className="text-right">Tests</Th>
                  <Th className={WIDER}>Ports and fakes</Th>
                  <Th>Invariants</Th>
                  <Th className={WIDE}>Last commit</Th>
                </tr>
              </thead>
              <tbody>
                {shown.map((layer) => (
                  <Row key={layer.id} layer={layer} invariantTexts={invariantTexts} />
                ))}
              </tbody>
            </Table>
          )}
        </Panel>
      ) : (
        isPending && (
          <Panel flush>
            <LoadingRows />
          </Panel>
        )
      )}
    </>
  );
}
