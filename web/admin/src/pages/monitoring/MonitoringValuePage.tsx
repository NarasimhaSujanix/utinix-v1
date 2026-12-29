// Monitoring & audit › Value report (/monitoring/value): the monthly report for leadership.
// Data: monitoring.getValueReport, monitoring.downloadValueReport.
import Box from "@mui/material/Box";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, BarChart, Loadable, PageHeader, Panel, Section, Text } from "../../components";

export default function MonitoringValuePage() {
  const q = useApiQuery(api.getValueReport);
  return (
    <Section>
      <Loadable query={q}>
        {(d) => (
          <>
            <PageHeader title={`Value report – ${d.month}`} subtitle="Questions answered, hours saved and adoption, for leadership." actions={<ActionButton ep={api.downloadValueReport} label="Download PDF" icon="dl" variant="primary" />} />
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fit, minmax(min(180px, 100%), 1fr))" }}>
              {d.figures.map((f) => <Panel key={f.label}><Box sx={{ fontSize: 26, fontWeight: 700 }}>{f.value}</Box><Text muted>{f.label}</Text></Panel>)}
            </Box>
            <Panel title="Highlights" outlined>
              <Box component="ul" sx={{ m: 0, pl: 2.5, fontSize: 13, lineHeight: 1.8 }}>{d.highlights.map((h) => <li key={h}>{h}</li>)}</Box>
              <Text muted>{d.method}</Text>
            </Panel>
            <Panel title="Hours saved by department"><BarChart series={d.hours} /></Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
