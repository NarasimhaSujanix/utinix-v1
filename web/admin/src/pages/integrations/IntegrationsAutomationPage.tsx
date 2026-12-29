// Integrations › Portal automation (/integrations/automation): systems with no API, automated through
// approved procedures on a five-step ladder. Data: integrations.getAutomation, integrations.recordProcedure.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/integrations";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Icon, Loadable, Modal, PageHeader, Panel, PersonAvatar, RowTable, Section, StatusChip, Text } from "../../components";

function Ladder({ step }: { step: number }) {
  return <Box sx={{ display: "flex", gap: 0.5 }} aria-label={`Step ${String(step)} of 5`}>{[1, 2, 3, 4, 5].map((i) => <Box key={i} sx={{ width: 16, height: 6, borderRadius: 3, bgcolor: i <= step ? "primary.main" : "action.selected" }} />)}</Box>;
}

function Record({ onClose }: { onClose: () => void }) {
  const send = useApiSend(api.recordProcedure);
  const [portal, setPortal] = useState("");
  const [flow, setFlow] = useState("");
  const [steps, setSteps] = useState("");
  return (
    <Modal open onClose={onClose} title="Record a procedure" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!portal.trim() || !flow.trim() || !steps.trim()} loading={send.pending} onClick={() => { send.send({ portal, flow, steps }, { done: (r) => r.message, then: onClose }); }}>Save procedure</Button></>}>
      <TextField label="Portal" placeholder="e.g. State pension portal" value={portal} onChange={(e) => { setPortal(e.target.value); }} />
      <TextField label="Flow" placeholder="e.g. Download monthly pension statement" value={flow} onChange={(e) => { setFlow(e.target.value); }} />
      <TextField label="Written procedure" multiline minRows={4} placeholder={"1. Sign in with the service account\n2. Open Reports › Monthly\n3. …"} value={steps} onChange={(e) => { setSteps(e.target.value); }} />
      <Text muted>Starts at step 1. Supervised runs come next; every submit, update, payment or delete waits for a person.</Text>
    </Modal>
  );
}

export default function IntegrationsAutomationPage() {
  const q = useApiQuery(api.getAutomation);
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader title="Portal automation" subtitle="Systems with no API, automated through approved procedures. Each flow climbs a five-step ladder – a trained agent only as a last resort." actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>Record a procedure</Button>} />
      <Loadable query={q}>
        {(d) => (
          <>
            <Panel title="The ladder" outlined>
              <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", md: "repeat(5, minmax(0, 1fr))" } }}>
                {d.ladder.map((x, i) => <Box key={x} sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}><Box><StatusChip label={`Step ${String(i + 1)}`} tone={i < 4 ? "pri" : "mut"} /></Box><Text>{x}</Text></Box>)}
              </Box>
            </Panel>
            <RowTable
              rows={d.items}
              columns={[
                { label: "Portal", width: "22%", render: (f) => <b style={{ fontSize: 13 }}>{f.portal}</b> },
                { label: "Flow", width: "26%", render: (f) => f.flow },
                { label: "Ladder", width: "16%", render: (f) => <Ladder step={f.ladder} /> },
                { label: "Runs", width: "8%", align: "right", render: (f) => f.runs },
                { label: "Success", width: "9%", align: "right", render: (f) => (f.success === null ? "—" : `${String(f.success)}%`) },
                { label: "Approver", width: "9%", render: (f) => <PersonAvatar name={f.approver} size={26} /> },
                { label: "Status", width: "10%", render: (f) => <StatusChip label={f.status} /> },
              ]}
            />
            <Text muted>Each flow uses one low-privilege account per application, on an isolated machine. Every submit, update, payment or delete waits for a person.</Text>
          </>
        )}
      </Loadable>
      {adding ? <Record onClose={() => { setAdding(false); }} /> : null}
    </Section>
  );
}
