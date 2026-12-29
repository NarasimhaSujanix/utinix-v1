// Monitoring & audit › Cost (/monitoring/cost): GPU time as a cost per department and per answer.
// Data: monitoring.getCost, monitoring.exportChargeback.
import Box from "@mui/material/Box";
import LinearProgress from "@mui/material/LinearProgress";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Loadable, PageHeader, RowTable, Section, StatGrid } from "../../components";

export default function MonitoringCostPage() {
  const q = useApiQuery(api.getCost);
  return (
    <Section>
      <PageHeader title="Cost by department" subtitle="GPU time on your own servers, converted into a figure per department and per answer." actions={<ActionButton ep={api.exportChargeback} label="Export chargeback" icon="dl" />} />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <RowTable
              rows={d.items}
              columns={[
                { label: "Department", width: "20%", render: (r) => <b style={{ fontSize: 13 }}>{r.department}</b> },
                { label: "Answers", width: "14%", align: "right", render: (r) => r.answers.toLocaleString("en-IN") },
                { label: "Tokens", width: "14%", align: "right", render: (r) => r.tokens },
                { label: "Cost", width: "14%", align: "right", render: (r) => `₹ ${r.cost.toLocaleString("en-IN")}` },
                { label: "Per answer", width: "12%", align: "right", render: (r) => `₹${r.perAnswer.toFixed(2)}` },
                { label: "Budget used", width: "26%", render: (r) => <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><LinearProgress variant="determinate" value={r.usedPct} color={r.over ? "error" : "primary"} sx={{ flex: 1, height: 6, borderRadius: 3 }} aria-label={`${r.department} budget used`} /><Box component="span" sx={{ fontSize: 12 }}>{r.usedPct}%</Box></Box> },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
