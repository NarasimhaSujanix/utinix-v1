// The Forge page: what is loaded, what it costs in memory, start, stop and switch, and the
// checks that say a model answers and how fast.
import { Cpu } from "lucide-react";
import { useOverview } from "@/api/hooks";
import { useChatAliases, useForgeModels } from "@/features/models/api";
import { AskModel } from "@/features/models/AskModel";
import { MemoryBudget } from "@/features/models/MemoryBudget";
import { ModelTable } from "@/features/models/ModelTable";
import { SelfTest } from "@/features/models/SelfTest";
import { SpeedTest } from "@/features/models/SpeedTest";
import { Empty, ErrorNote, PageHeader, Panel, Skeleton } from "@/ui";

export default function ModelsPage() {
  const overview = useOverview();
  const forge = useForgeModels();
  const aliases = useChatAliases();
  const services = overview.data?.services;
  // The overview is the shared poll; the model route carries the same figures if it is late.
  const memory = overview.data?.host.memory ?? forge.data?.memory;
  const sampledAt = overview.data ? overview.dataUpdatedAt : forge.dataUpdatedAt;
  const models = forge.data?.models;
  const running = models?.filter((model) => model.state === "running").length ?? 0;

  return (
    <>
      <PageHeader
        title="Models"
        subtitle="The Forge model servers on this machine. One start, stop or switch runs at a time: vLLM measures free memory while it loads, so two loads at once would race."
        actions={
          models !== undefined && (
            <span className="tnum text-sm text-ink-2">
              {running} of {models.length} running
            </span>
          )
        }
      />

      <div className="space-y-4">
        {memory !== undefined ? (
          <MemoryBudget memory={memory} sampledAt={sampledAt} models={models ?? []} services={services} />
        ) : overview.isError && forge.isError ? (
          <ErrorNote error={overview.error} what="the memory figures" />
        ) : (
          <Panel title="Memory budget">
            <div className="space-y-4">
              <Skeleton className="h-12 w-2/3" />
              <Skeleton className="h-3 w-full" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          </Panel>
        )}

        <Panel
          flush
          title="Servers"
          hint="Start, stop or switch. A start takes 1 to 2 minutes and is refused if it would take free memory under the floor."
        >
          {forge.data ? (
            forge.data.models.length > 0 ? (
              <ModelTable data={forge.data} services={services} aliases={aliases.data} />
            ) : (
              <Empty icon={Cpu} title="No model in the catalogue">
                deploy/cortex/catalogue.yaml lists no server.
              </Empty>
            )
          ) : forge.isError ? (
            <div className="p-4">
              <ErrorNote error={forge.error} what="the models" />
            </div>
          ) : (
            <div className="space-y-2 p-4" role="status" aria-label="Loading the models">
              {Array.from({ length: 5 }, (_unused, index) => (
                <Skeleton key={index} className="h-9 w-full" />
              ))}
            </div>
          )}
        </Panel>

        <div className="grid items-start gap-4 xl:grid-cols-2">
          <AskModel
            aliases={aliases.data}
            aliasError={aliases.isError ? aliases.error : null}
            loading={aliases.isPending}
            models={models}
          />
          <div className="space-y-4">
            <SelfTest />
            <SpeedTest aliases={aliases.data} />
          </div>
        </div>
      </div>
    </>
  );
}
