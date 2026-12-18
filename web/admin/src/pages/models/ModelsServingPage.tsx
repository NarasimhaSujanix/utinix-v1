// Models & GPUs › GPU serving (/models/serving).
// Data: models.getServingSummary, models.listServing, models.healthCheck.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import type { ServingRow } from "../../api/types/models";
import type { Column } from "../../components";
import { ActionButton, DataTable, Loadable, PageHeader, RichCell, Section, StatGrid } from "../../components";

const colsServing: Column<ServingRow>[] = [
  { label: "Pool", width: "12%", render: (r) => <RichCell text={r.pool} bold /> },
  { label: "Hardware", width: "16%", render: (r) => <RichCell text={r.hardware} /> },
  { label: "Serving", width: "22%", render: (r) => <RichCell text={r.serving} /> },
  { label: "GPU use", width: "18%", render: (r) => <RichCell note={r.gpuUse} pct={r.gpuUsePct} /> },
  { label: "Memory", width: "8%", align: "right", render: (r) => <RichCell text={r.memory} /> },
  { label: "Queue", width: "7%", align: "right", render: (r) => <RichCell text={r.queue} /> },
  { label: "Profile", width: "7%", render: (r) => <RichCell status={r.profile} /> },
  { label: "Health", width: "10%", render: (r) => <RichCell status={r.health} /> },
];

export default function ModelsServingPage() {
  const summary = useApiQuery(api.getServingSummary);
  const qServing = useApiQuery(api.listServing);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"GPU serving"}
              subtitle={"Models run on GPU servers you own. Each pool has a sized profile and a warm standby."}
              actions={
                <>
                  <ActionButton ep={api.healthCheck} label={"Health check"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qServing} columns={colsServing} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
