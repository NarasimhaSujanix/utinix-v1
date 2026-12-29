// Guardrails › Overview (/guardrails/overview): today's figures, the checks at each stage of the
// request path and the latest decisions. Data: guardrails.getGuardrailsOverview.
import Box from "@mui/material/Box";
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import { Breakdown, Heading, Loadable, NavButton, NavLink, PageHeader, Panel, Section, Split, StatGrid, StatusChip, Text } from "../../components";
import { DecisionTable } from "./guardParts";

export default function GuardrailsOverviewPage() {
  const q = useApiQuery(api.getGuardrailsOverview);
  return (
    <Section>
      <PageHeader
        title="Guardrails"
        subtitle="Executable controls around the model: every question and every answer, checked, logged and tested."
        actions={<><NavButton to="/guardrails/redteam" label="Run red-team suite" icon="play" /><NavButton to="/guardrails/checks" label="Configure checks" variant="primary" /></>}
      />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
              {d.stages.map((s) => (
                <Panel key={s.stage} outlined>
                  <Box sx={{ display: "flex", alignItems: "center" }}><b style={{ flex: 1 }}>{s.label}</b><StatusChip label={String(s.checks.length)} tone="mut" /></Box>
                  <Text muted>{s.note}</Text>
                  {s.checks.map((c) => (
                    <Box key={c.name} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                      <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: c.mode === "Enforce" ? "success.main" : "warning.main" }} title={c.mode} />
                      <Box component="span" sx={{ flex: 1 }}>{c.name}</Box>
                      <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{c.last24h.toLocaleString("en-IN")}</Box>
                    </Box>
                  ))}
                </Panel>
              ))}
            </Box>
            <Split>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
                <Heading aside={<NavLink to="/guardrails/decisions">Decision log</NavLink>}>Latest decisions</Heading>
                <DecisionTable rows={d.latest} />
              </Box>
              <Panel title="Decisions today">
                <Breakdown items={d.today} />
                <Text muted>Every decision is logged with the rule, version, reason and request ID.</Text>
              </Panel>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
