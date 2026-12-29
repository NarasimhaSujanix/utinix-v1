// Integrations › Channels (/integrations/channels): where staff can reach the assistants. A row opens
// the channel to choose its assistants and languages.
// Data: integrations.getChannels, integrations.updateChannelsSettings, integrations.updateChannel.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/integrations";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ChannelRow } from "../../api/types/integrations";
import { Heading, IconBox, Loadable, PageHeader, Panel, RowTable, Section, SettingRow, SettingSwitch, SidePanel, StatusChip, Text } from "../../components";

function ChannelPanel({ c, choices, onClose }: { c: ChannelRow; choices: string[]; onClose: () => void }) {
  const send = useApiSend(api.updateChannel);
  const [chosen, setChosen] = useState(() => choices.filter((x) => c.assistants === "All" || c.assistants.includes(x.split(" ")[0] ?? x)));
  const [languages, setLanguages] = useState("English, Hindi, Bengali");
  return (
    <SidePanel open onClose={onClose} title={c.name} sub={c.how} icon={<IconBox icon="chat" />} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} disabled={!chosen.length} onClick={() => { send.send({ assistants: chosen, languages }, { params: { channelId: c.id }, done: (r) => r.message, then: onClose }); }}>Save</Button></>}>
      <Box><StatusChip label={c.status} /></Box>
      <Heading>Assistants on this channel</Heading>
      {choices.map((x) => <FormControlLabel key={x} label={x} control={<Checkbox size="small" checked={chosen.includes(x)} onChange={(_, v) => { setChosen((s) => (v ? [...s, x] : s.filter((y) => y !== x))); }} />} />)}
      <TextField select label="Languages" value={languages} onChange={(e) => { setLanguages(e.target.value); }}>{["English, Hindi, Bengali", "English only"].map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
    </SidePanel>
  );
}

export default function IntegrationsChannelsPage() {
  const q = useApiQuery(api.getChannels);
  const [open, setOpen] = useState<ChannelRow | null>(null);
  return (
    <Section>
      <PageHeader title="Channels" subtitle="Where staff can reach the assistants – not only the Utinix workspace." />
      <Loadable query={q}>
        {(d) => (
          <>
            <RowTable
              rows={d.items}
              onRowClick={setOpen}
              rowLabel={(c) => `Open ${c.name}`}
              columns={[
                { label: "Channel", width: "22%", render: (c) => <b style={{ fontSize: 13 }}>{c.name}</b> },
                { label: "How", width: "28%", render: (c) => <Text>{c.how}</Text> },
                { label: "Assistants", width: "28%", render: (c) => <Text>{c.assistants}</Text> },
                { label: "Users", width: "10%", align: "right", render: (c) => (c.users ? c.users.toLocaleString("en-IN") : "—") },
                { label: "Status", width: "12%", render: (c) => <StatusChip label={c.status} /> },
              ]}
            />
            <Panel outlined>
              <SettingRow label="Low-bandwidth mode for field offices" note="Text first, images on tap, shorter answers"><SettingSwitch ep={api.updateChannelsSettings} field="lowBandwidth" value={d.lowBandwidth} label="Low bandwidth" /></SettingRow>
              <SettingRow label="Same guardrails and audit on every channel" note="Cannot be turned off"><Switch size="small" checked disabled slotProps={{ input: { "aria-label": "Same guardrails" } }} /></SettingRow>
            </Panel>
            {open ? <ChannelPanel c={open} choices={d.assistantChoices} onClose={() => { setOpen(null); }} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
