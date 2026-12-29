// Monitoring & audit › Usage (/monitoring/usage): adoption by department, assistant and office.
// Data: monitoring.getUsage.
import Box from "@mui/material/Box";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { BarChart, Breakdown, Columns, Loadable, PageHeader, Panel, RowTable, Section, StatGrid, Text } from "../../components";

const PERIODS = ["Last 30 days", "Last 7 days", "This quarter"];

export default function MonitoringUsagePage() {
  const [period, setPeriod] = useState(PERIODS[0] ?? "");
  const q = useApiQuery(api.getUsage, undefined, { period }, { keepPrevious: true });
  return (
    <Section>
      <PageHeader
        title="Usage and adoption"
        subtitle="By department, assistant and office."
        actions={<TextField select size="small" value={period} onChange={(e) => { setPeriod(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Period" } }} sx={{ minWidth: 160 }}>{PERIODS.map((p) => <MenuItem key={p} value={p}>{p}</MenuItem>)}</TextField>}
      />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <Panel title="Questions per day" aside={<Text muted>thousands</Text>}><BarChart series={d.days} /></Panel>
            <Columns cols={2}>
              <Panel title="By department"><Breakdown items={d.departments} /></Panel>
              <Panel title="Adoption by office"><Breakdown items={d.offices} /></Panel>
            </Columns>
            <RowTable
              rows={d.assistants}
              columns={[
                { label: "Assistant", width: "34%", render: (a) => a.name },
                { label: "Questions", width: "16%", align: "right", render: (a) => a.questions.toLocaleString("en-IN") },
                { label: "Users", width: "16%", align: "right", render: (a) => a.users.toLocaleString("en-IN") },
                { label: "Helpful", width: "16%", align: "right", render: (a) => `${String(a.helpful)}%` },
                { label: "Trend", width: "18%", align: "right", render: (a) => <Box component="span" sx={{ color: "success.main" }}>▲ {a.trend}%</Box> },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
