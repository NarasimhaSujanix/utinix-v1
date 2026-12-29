// Monitoring & audit › Traces (/monitoring/traces?request=…): every step of one request, with its
// source and checks. Other pages link here with the request ID. Data: monitoring.getTrace.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { useSearchParams } from "react-router";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { Loadable, PageHeader, Panel, Section, StatusChip, Text, TraceWaterfall } from "../../components";

export default function MonitoringTracesPage() {
  const [params, setParams] = useSearchParams();
  const request = params.get("request") ?? "req_8f21c0";
  const [draft, setDraft] = useState(request);
  const q = useApiQuery(api.getTrace, { requestId: request });
  return (
    <Section>
      <PageHeader title="Traces" subtitle="Exactly why an answer came out the way it did – every step, source and check." />
      <Box component="form" sx={{ display: "flex", gap: 1 }} onSubmit={(e) => { e.preventDefault(); setParams({ request: draft.trim() }); }}>
        <TextField size="small" value={draft} onChange={(e) => { setDraft(e.target.value); }} placeholder="Paste a request ID, e.g. req_8f21c0" slotProps={{ htmlInput: { "aria-label": "Request ID" } }} sx={{ minWidth: 280 }} />
        <Button type="submit" variant="outlined">Find</Button>
      </Box>
      <Loadable query={q}>
        {(t) => (
          <Panel outlined>
            <Box sx={{ display: "flex", gap: 1.5, alignItems: "center", flexWrap: "wrap" }}><b style={{ flex: 1 }}>{t.request} · {t.assistant}</b><Text muted>{t.when} · {t.took} · {t.askedFrom}</Text><StatusChip label={t.decision} /></Box>
            <Box sx={{ p: 1.25, borderRadius: 2, border: "1px solid", borderColor: "divider", fontSize: 13 }}>Q: {t.question}</Box>
            <TraceWaterfall spans={t.spans} />
            <Box sx={{ p: 1.25, borderRadius: 2, border: "1px solid", borderColor: "divider", fontSize: 13 }}><b>Answer:</b> {t.answer}</Box>
          </Panel>
        )}
      </Loadable>
    </Section>
  );
}
