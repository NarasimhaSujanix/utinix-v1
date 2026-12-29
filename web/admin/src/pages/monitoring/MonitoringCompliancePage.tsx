// Monitoring & audit › Compliance evidence (/monitoring/compliance): controls and evidence mapped to
// the guidelines IT and audit already use. Data: monitoring.getCompliance, monitoring.downloadEvidence.
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { ActionButton, Columns, Icon, IconBox, Loadable, PageHeader, Panel, Section, StatusChip, Text } from "../../components";

export default function MonitoringCompliancePage() {
  const q = useApiQuery(api.getCompliance);
  const send = useApiSend(api.downloadEvidence);
  return (
    <Section>
      <PageHeader title="Compliance evidence" subtitle="Architecture, controls and evidence mapped to the guidelines your IT and audit teams already use." actions={<ActionButton ep={api.downloadEvidence} label="Download evidence pack" icon="dl" variant="primary" />} />
      <Loadable query={q}>
        {(d) => (
          <Columns cols={2}>
            {d.frameworks.map((c) => (
              <Panel key={c.id} outlined>
                <Box sx={{ display: "flex", gap: 1.5, alignItems: "center" }}>
                  <IconBox icon="shield" />
                  <Box sx={{ flex: 1 }}><b style={{ fontSize: 13 }}>{c.name}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{c.area}</Box></Box>
                  <StatusChip label={`${String(c.met)}/${String(c.controls)} controls`} tone={c.met === c.controls ? "ok" : "warn"} />
                </Box>
                <LinearProgress variant="determinate" value={(c.met / c.controls) * 100} sx={{ height: 6, borderRadius: 3 }} aria-label={`${c.name} controls met`} />
                <Text bold>Evidence</Text>
                {c.evidence.map((e) => (
                  <Box key={e} sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}>
                    <Icon name="check" fontSize="small" /><Box component="span" sx={{ flex: 1 }}>{e}</Box>
                    <IconButton size="small" aria-label={`Download ${e}`} onClick={() => { send.send({ framework: c.id, item: e }, { done: (r) => r.message }); }}><Icon name="dl" fontSize="small" /></IconButton>
                  </Box>
                ))}
              </Panel>
            ))}
          </Columns>
        )}
      </Loadable>
    </Section>
  );
}
