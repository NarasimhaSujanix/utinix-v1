// Monitoring & audit › Cost by department (/monitoring/cost).
// Data: monitoring.getCostSummary, monitoring.listCost, monitoring.exportChargeback.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import type { CostRow } from "../../api/types/monitoring";
import type { Column } from "../../components";
import { ActionButton, DataTable, Loadable, PageHeader, RichCell, Section, StatGrid } from "../../components";

const colsCost: Column<CostRow>[] = [
  { label: "Department", width: "20%", render: (r) => <RichCell text={r.department} bold /> },
  { label: "Answers", width: "14%", align: "right", render: (r) => <RichCell text={r.answers} /> },
  { label: "Tokens", width: "14%", align: "right", render: (r) => <RichCell text={r.tokens} /> },
  { label: "Cost", width: "14%", align: "right", render: (r) => <RichCell text={r.cost} /> },
  { label: "Per answer", width: "12%", align: "right", render: (r) => <RichCell text={r.perAnswer} /> },
  { label: "Budget used", width: "26%", render: (r) => <RichCell note={r.budgetUsed} pct={r.budgetUsedPct} /> },
];

export default function MonitoringCostPage() {
  const summary = useApiQuery(api.getCostSummary);
  const qCost = useApiQuery(api.listCost);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Cost by department"}
              subtitle={"GPU time on your own servers, converted into a figure per department and per answer."}
              actions={
                <>
                  <ActionButton ep={api.exportChargeback} label={"Export chargeback"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qCost} columns={colsCost} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
