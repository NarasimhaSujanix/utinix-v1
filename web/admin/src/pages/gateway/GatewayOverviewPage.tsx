// AI gateway › Overview (/gateway/overview): today's traffic, requests by hour, model health, usage
// by department and what needs attention. Data: gateway.getGatewayOverview, gateway.exportGatewayReport.
import Box from "@mui/material/Box";
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, BarChart, Breakdown, Columns, Icon, Loadable, PageHeader, Panel, Section, Split, StatGrid, StatusChip, Text } from "../../components";

export default function GatewayOverviewPage() {
  const q = useApiQuery(api.getGatewayOverview);
  const outside = q.data?.outsideProviders ?? [];
  // The provider chip waits for the data: while loading or on an error it would claim sovereign mode.
  return (
    <Section>
      <PageHeader
        title="AI gateway"
        subtitle="Every assistant and app calls one endpoint. Conduit picks the model, checks who is asking, applies budgets and records the cost."
        actions={<>{q.data ? <StatusChip label={outside.length ? `Outside models on · ${outside.join(", ")}` : "No external AI providers · locked by policy"} tone={outside.length ? "warn" : "sec"} /> : null}<ActionButton ep={api.exportGatewayReport} label="Export report" icon="dl" /></>}
      />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <Split>
              <Panel title="Requests by hour" aside={<Text muted>{d.hours.unit === "requests" ? "requests, last 24 h" : "thousands, today"}</Text>}><BarChart series={d.hours} /></Panel>
              <Panel title="Model health">
                {d.health.map((m) => (
                  <Box key={m.model} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                    <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: m.ok ? "success.main" : "warning.main" }} />
                    <Box sx={{ flex: 1 }}><b>{m.model}</b> <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{m.pool}</Box></Box>
                    <Box component="span" sx={{ fontWeight: m.ok ? 400 : 700, color: m.ok ? "text.secondary" : "text.primary" }}>{m.p95}</Box>
                  </Box>
                ))}
              </Panel>
            </Split>
            <Columns cols={2}>
              <Panel title="Usage by department" aside={<Text muted>Share of tokens</Text>}><Breakdown items={d.departments} /></Panel>
              <Panel title="Needs attention">
                {d.attention.map((a) => (
                  <Box key={a.title} sx={{ display: "flex", gap: 1, alignItems: "flex-start", fontSize: 13 }}>
                    <Icon name="alert" fontSize="small" />
                    <Box><b>{a.title}</b><Box sx={{ color: "text.secondary" }}>{a.note}</Box></Box>
                  </Box>
                ))}
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
