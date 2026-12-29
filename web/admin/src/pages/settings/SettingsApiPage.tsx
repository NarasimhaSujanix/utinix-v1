// Settings › Admin API & webhooks (/settings/api): automate admin tasks and send events to your own
// systems. Data: settings.getApi, settings.addWebhook.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/settings";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { CodeBlock, Icon, KeyValues, Loadable, Modal, PageHeader, Panel, RowTable, Section, StatusChip, Text } from "../../components";

function NewWebhook({ events, onClose }: { events: string[]; onClose: () => void }) {
  const send = useApiSend(api.addWebhook);
  const [url, setUrl] = useState("https://");
  const [chosen, setChosen] = useState<string[]>([]);
  return (
    <Modal open onClose={onClose} title="Add webhook" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!chosen.length || url.length < 10} loading={send.pending} onClick={() => { send.send({ url, events: chosen }, { done: (r) => r.message, then: onClose }); }}>Add webhook</Button></>}>
      <TextField label="Endpoint (https)" value={url} onChange={(e) => { setUrl(e.target.value); }} />
      <Text bold>Events</Text>
      <Box sx={{ display: "grid", gridTemplateColumns: "1fr 1fr" }}>
        {events.map((e) => <FormControlLabel key={e} label={<code>{e}</code>} control={<Checkbox size="small" checked={chosen.includes(e)} onChange={(_, v) => { setChosen((c) => (v ? [...c, e] : c.filter((x) => x !== e))); }} />} />)}
      </Box>
      <Text muted>Every delivery is signed; your endpoint can verify it with the signing key in Deployment › Keys.</Text>
    </Modal>
  );
}

export default function SettingsApiPage() {
  const q = useApiQuery(api.getApi);
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader title="Admin API and webhooks" subtitle="Automate admin tasks and send events to your own systems." />
      <Loadable query={q}>
        {(d) => (
          <Box sx={{ maxWidth: 860, display: "flex", flexDirection: "column", gap: 2 }}>
            <Panel title="Admin API" outlined>
              <CodeBlock>{d.examples}</CodeBlock>
              <KeyValues items={d.details} />
            </Panel>
            <RowTable
              rows={d.webhooks}
              columns={[
                { label: "Webhook", width: "34%", render: (w) => <code style={{ fontSize: 13 }}>{w.url}</code> },
                { label: "Events", width: "40%", render: (w) => <Text>{w.events}</Text> },
                { label: "Status", width: "26%", render: (w) => <StatusChip label={w.status} /> },
              ]}
            />
            <Box><Button startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>Add webhook</Button></Box>
            {adding ? <NewWebhook events={d.eventTypes} onClose={() => { setAdding(false); }} /> : null}
          </Box>
        )}
      </Loadable>
    </Section>
  );
}
