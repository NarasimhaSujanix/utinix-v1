// Settings › Branding & banners (/settings/branding): your name, accent colour and disclaimer on the
// workspace, with a live preview, and banners to every user or one group.
// Data: settings.getBranding, settings.updateBranding, settings.createBanner.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/settings";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { BrandingView } from "../../api/types/settings";
import { BrandLogo } from "../../components/BrandLogo";
import { Callout, Columns, Field, Heading, Icon, Loadable, Modal, PageHeader, Panel, RowTable, Section, SettingInput, Split, StatusChip, Text } from "../../components";

const TYPES = ["Information", "Maintenance", "Warning"];

function NewBanner({ view, onClose }: { view: BrandingView; onClose: () => void }) {
  const send = useApiSend(api.createBanner);
  const [type, setType] = useState(TYPES[0] ?? "");
  const [audience, setAudience] = useState(view.audiences[0] ?? "");
  const [message, setMessage] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [dismissible, setDismissible] = useState(true);
  const publish = () => { send.send({ type, audience, message, dismissible, ...(start ? { start } : {}), ...(end ? { end } : {}) }, { done: (r) => r.message, then: onClose }); };
  return (
    <Modal open onClose={onClose} title="New banner" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!message.trim()} loading={send.pending} onClick={publish}>Publish banner</Button></>}>
      <Columns cols={2}>
        <TextField select label="Type" value={type} onChange={(e) => { setType(e.target.value); }}>{TYPES.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}</TextField>
        <TextField select label="Audience" value={audience} onChange={(e) => { setAudience(e.target.value); }}>{view.audiences.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}</TextField>
      </Columns>
      <TextField label="Message" multiline minRows={2} value={message} onChange={(e) => { setMessage(e.target.value); }} />
      <Columns cols={2}>
        <TextField label="Start" type="date" value={start} onChange={(e) => { setStart(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField label="End" type="date" value={end} onChange={(e) => { setEnd(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
      </Columns>
      <FormControlLabel control={<Checkbox checked={dismissible} onChange={(_, v) => { setDismissible(v); }} />} label="People can dismiss it" />
    </Modal>
  );
}

function Accents({ view }: { view: BrandingView }) {
  const send = useApiSend(api.updateBranding);
  return (
    <Box sx={{ display: "flex", gap: 1.5 }}>
      {view.accents.map((c) => (
        <Box key={c} component="button" type="button" aria-label={`Accent colour ${c}`} aria-pressed={c === view.settings.accent} onClick={() => { send.send({ accent: c }, { done: () => "Accent colour updated" }); }} sx={{ width: 32, height: 32, borderRadius: "50%", border: 0, cursor: "pointer", bgcolor: c, outline: c === view.settings.accent ? "2px solid" : "none", outlineColor: "text.primary", outlineOffset: 2 }} />
      ))}
    </Box>
  );
}

export default function SettingsBrandingPage() {
  const q = useApiQuery(api.getBranding);
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader title="Branding and banners" subtitle="Your name, logo and colours on the workspace, and messages to every user." />
      <Loadable query={q}>
        {(d) => (
          <>
            <Split>
                <Panel outlined>
                  <Columns cols={2}>
                    <Field label="Workspace name" hint="Shown to staff, e.g. your utility’s own assistant name."><SettingInput ep={api.updateBranding} field="workspaceName" value={d.settings.workspaceName} label="Workspace name" /></Field>
                    <Field label="Sign-in page message"><SettingInput ep={api.updateBranding} field="signInMessage" value={d.settings.signInMessage} label="Sign-in page message" /></Field>
                  </Columns>
                  <Field label="Accent colour"><Accents view={d} /></Field>
                  <Field label="Disclaimer under every answer"><SettingInput ep={api.updateBranding} field="disclaimer" value={d.settings.disclaimer} label="Disclaimer under every answer" /></Field>
                  <Text muted>Changes save when you leave each field.</Text>
                </Panel>
                <Panel title="Preview">
                  <Box sx={{ p: 1.5, border: "1px solid", borderColor: "divider", borderRadius: 2, display: "flex", flexDirection: "column", gap: 1 }}>
                    <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><BrandLogo size={30} /><b>{d.settings.workspaceName}</b></Box>
                    {d.banners[0] ? <Callout>{d.banners[0].message}</Callout> : null}
                    <Text muted>{d.settings.disclaimer}</Text>
                  </Box>
                </Panel>
            </Split>
            <Box sx={{ display: "flex", alignItems: "center" }}><Box sx={{ flex: 1 }}><Heading>Banners</Heading></Box><Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>New banner</Button></Box>
            <RowTable
              rows={d.banners}
              columns={[
                { label: "Type", width: "14%", render: (b) => <b style={{ fontSize: 13 }}>{b.type}</b> },
                { label: "Message", width: "44%", render: (b) => <Text>{b.message}</Text> },
                { label: "Audience", width: "14%", render: (b) => b.audience },
                { label: "When", width: "16%", render: (b) => <Text>{b.when}</Text> },
                { label: "Status", width: "12%", render: (b) => <StatusChip label={b.status} /> },
              ]}
            />
            {adding ? <NewBanner view={d} onClose={() => { setAdding(false); }} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
