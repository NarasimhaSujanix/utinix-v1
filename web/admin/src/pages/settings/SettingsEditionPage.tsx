// Settings › Edition & support (/settings/edition): editions, subscription and support cases.
// Data: settings.getEditionSummary, settings.contactSupport, settings.askAboutSovereign.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/settings";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { ActionButton, KeyValues, Loadable, Modal, PageHeader, Panel, Section, StatusChip, Text } from "../../components";

const SEVERITIES = ["P3 – question or minor issue", "P2 – degraded service", "P1 – service down"];

function SupportCase({ onClose }: { onClose: () => void }) {
  const send = useApiSend(api.contactSupport);
  const [severity, setSeverity] = useState(SEVERITIES[0] ?? "");
  const [description, setDescription] = useState("");
  return (
    <Modal open onClose={onClose} title="Contact Utinix support" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!description.trim()} loading={send.pending} onClick={() => { send.send({ severity, description }, { done: (r) => r.message, then: onClose }); }}>Open case</Button></>}>
      <TextField select label="Severity" value={severity} onChange={(e) => { setSeverity(e.target.value); }}>{SEVERITIES.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}</TextField>
      <TextField label="What is happening?" multiline minRows={4} value={description} onChange={(e) => { setDescription(e.target.value); }} />
      <Text muted>Goes to your named support engineer. You can also write to hello@utinixai.com.</Text>
    </Modal>
  );
}

export default function SettingsEditionPage() {
  const q = useApiQuery(api.getEditionSummary);
  const [asking, setAsking] = useState(false);
  return (
    <Section>
      <PageHeader title="Edition and support" subtitle="No per-user, per-question or per-GPU licence fee. You pay for implementation and an annual support subscription." />
      <Loadable query={q}>
        {(d) => (
          <>
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fit, minmax(min(240px, 100%), 1fr))" }}>
              {d.editions.map((e) => (
                <Box key={e.name} sx={{ borderRadius: 3, outline: e.current ? "2px solid" : "none", outlineColor: "primary.main" }}><Panel outlined>
                  <Box sx={{ display: "flex", alignItems: "center" }}><b style={{ fontSize: 18, flex: 1 }}>{e.name}</b>{e.current ? <StatusChip label="Your edition" tone="pri" /> : null}</Box>
                  <Text muted>{e.forWhom}</Text>
                  <KeyValues items={[{ label: "Deployment", value: e.deployment }, { label: "Support", value: e.support }]} />
                </Panel></Box>
              ))}
            </Box>
            <Box sx={{ maxWidth: 760 }}><Panel outlined>
              <KeyValues items={d.details} />
              {d.openCases.map((c) => <Text key={c.id} muted>{c.id} · {c.severity} · {c.summary} · opened {c.opened}</Text>)}
              <Box sx={{ display: "flex", gap: 1 }}>
                <Button variant="outlined" onClick={() => { setAsking(true); }}>Contact support</Button>
                <ActionButton ep={api.askAboutSovereign} label="Ask about Sovereign" />
              </Box>
            </Panel></Box>
          </>
        )}
      </Loadable>
      {asking ? <SupportCase onClose={() => { setAsking(false); }} /> : null}
    </Section>
  );
}
