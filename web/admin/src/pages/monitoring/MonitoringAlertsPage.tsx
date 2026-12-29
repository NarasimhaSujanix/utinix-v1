// Monitoring & audit › Alerts (/monitoring/alerts): open alerts to acknowledge, and alert rules.
// Data: monitoring.listAlerts, monitoring.acknowledgeAlert, monitoring.createAlertRule.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AlertRow, AlertsView } from "../../api/types/monitoring";
import { Columns, Heading, Icon, Loadable, Modal, PageHeader, Panel, RowTable, Section, StatusChip, Text } from "../../components";

function Alert({ a }: { a: AlertRow }) {
  const send = useApiSend(api.acknowledgeAlert);
  return (
    <Panel outlined>
      <Box sx={{ display: "flex", gap: 1.5, alignItems: "flex-start", flexWrap: "wrap" }}>
        <Box sx={{ color: a.level === "crit" ? "error.main" : a.level === "warn" ? "warning.main" : "text.disabled" }}><Icon name={a.level === "info" ? "info" : "alert"} /></Box>
        <Box sx={{ flex: "1 1 300px" }}><b style={{ fontSize: 13 }}>{a.title}</b><Box sx={{ fontSize: 13, color: "text.secondary" }}>{a.note}</Box></Box>
        <Text muted>{a.time}</Text>
        <StatusChip label={a.status} />
        {a.status === "Open" ? <Button size="small" variant="outlined" loading={send.pending} onClick={() => { send.send({}, { params: { alertId: a.id }, done: (r) => r.message }); }}>Acknowledge</Button> : null}
      </Box>
    </Panel>
  );
}

function NewRule({ view, onClose }: { view: AlertsView; onClose: () => void }) {
  const send = useApiSend(api.createAlertRule);
  const [watch, setWatch] = useState(view.watch[0] ?? "");
  const [condition, setCondition] = useState("above 85%");
  const [notify, setNotify] = useState(view.channels[0] ?? "");
  return (
    <Modal open onClose={onClose} title="New alert rule" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!condition.trim()} loading={send.pending} onClick={() => { send.send({ watch, condition, notify }, { done: (r) => r.message, then: onClose }); }}>Create rule</Button></>}>
      <TextField select label="Watch" value={watch} onChange={(e) => { setWatch(e.target.value); }}>{view.watch.map((w) => <MenuItem key={w} value={w}>{w}</MenuItem>)}</TextField>
      <Columns cols={2}>
        <TextField label="Condition" value={condition} onChange={(e) => { setCondition(e.target.value); }} />
        <TextField select label="Notify" value={notify} onChange={(e) => { setNotify(e.target.value); }}>{view.channels.map((w) => <MenuItem key={w} value={w}>{w}</MenuItem>)}</TextField>
      </Columns>
    </Modal>
  );
}

export default function MonitoringAlertsPage() {
  const q = useApiQuery(api.listAlerts);
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader title="Alerts" subtitle="Early warnings on GPUs, budgets, connectors, drift and failures." actions={<Button startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>New alert rule</Button>} />
      <Loadable query={q}>
        {(d) => (
          <>
            {d.alerts.map((a) => <Alert key={a.id} a={a} />)}
            <Heading>Rules</Heading>
            <RowTable
              rows={d.rules}
              columns={[
                { label: "Rule", width: "40%", render: (r) => r.rule },
                { label: "Threshold", width: "25%", render: (r) => <Text>{r.threshold}</Text> },
                { label: "Notify", width: "35%", render: (r) => <Text>{r.notify}</Text> },
              ]}
            />
            {adding ? <NewRule view={d} onClose={() => { setAdding(false); }} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
