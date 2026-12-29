// Settings › Data & privacy (/settings/data): retention, legal holds, eDiscovery and DPDP requests.
// eDiscovery and erasure need a second approver. Audit retention cannot go below 180 days (I-11).
// Data: settings.getDataPrivacy, settings.updateRetention, settings.createHold, settings.requestSearch,
// settings.erasePersonData.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/settings";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { DataView } from "../../api/types/settings";
import { Columns, Heading, Icon, Loadable, Modal, PageHeader, Panel, RowTable, Section, SettingSelect, StatusChip, Text } from "../../components";

function NewHold({ onClose }: { onClose: () => void }) {
  const send = useApiSend(api.createHold);
  const [name, setName] = useState("");
  const [covers, setCovers] = useState("");
  return (
    <Modal open onClose={onClose} title="New legal hold" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!name.trim() || !covers.trim()} loading={send.pending} onClick={() => { send.send({ name, covers }, { done: (r) => r.message, then: onClose }); }}>Create hold</Button></>}>
      <TextField label="Hold name" placeholder="e.g. Vigilance case V-2026-130" value={name} onChange={(e) => { setName(e.target.value); }} />
      <TextField label="Covers (people or group)" placeholder="e.g. Procurement-CO" value={covers} onChange={(e) => { setCovers(e.target.value); }} />
      <Text muted>Items under a hold are kept even after their retention period, until the hold ends.</Text>
    </Modal>
  );
}

function Erase({ view, onClose }: { view: DataView; onClose: () => void }) {
  const send = useApiSend(api.erasePersonData);
  const [personId, setPersonId] = useState(view.people[0]?.id ?? "");
  return (
    <Modal open onClose={onClose} title="Erase a person’s data" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" color="error" loading={send.pending} onClick={() => { send.send({ personId }, { done: (r) => r.message, then: onClose }); }}>Erase data</Button></>}>
      <TextField select label="Person" value={personId} onChange={(e) => { setPersonId(e.target.value); }}>{view.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.label}</MenuItem>)}</TextField>
      <Text muted>Deletes their chats, files, memory and personal assistants. Audit records are kept for 180 days as the law requires, then deleted. Items under legal hold are kept until the hold ends.</Text>
    </Modal>
  );
}

function Search() {
  const send = useApiSend(api.requestSearch);
  const [who, setWho] = useState("");
  const [keywords, setKeywords] = useState("");
  const [dates, setDates] = useState("Last 90 days");
  return (
    <Panel title="eDiscovery search" outlined>
      <Columns cols={3}>
        <TextField size="small" label="People or group" placeholder="e.g. Procurement-CO" value={who} onChange={(e) => { setWho(e.target.value); }} />
        <TextField size="small" label="Keywords" placeholder="e.g. TD-77" value={keywords} onChange={(e) => { setKeywords(e.target.value); }} />
        <TextField size="small" select label="Dates" value={dates} onChange={(e) => { setDates(e.target.value); }}>{["Last 90 days", "Last 180 days"].map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}</TextField>
      </Columns>
      <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>
        <Box sx={{ flex: 1 }}><Text muted>Searches chats, files and tool calls. Needs two approvers; every search is logged.</Text></Box>
        <Button variant="contained" disabled={!who.trim() && !keywords.trim()} loading={send.pending} onClick={() => { send.send({ who, keywords, dates }, { done: (r) => r.message, then: () => { setWho(""); setKeywords(""); } }); }}>Request search</Button>
      </Box>
    </Panel>
  );
}

export default function SettingsDataPage() {
  const q = useApiQuery(api.getDataPrivacy);
  const [modal, setModal] = useState<"hold" | "erase" | null>(null);
  return (
    <Section>
      <PageHeader title="Data and privacy" subtitle="Retention, legal holds, eDiscovery and DPDP requests. All data stays in India." actions={<StatusChip label="Data in India only" tone="sec" />} />
      <Loadable query={q}>
        {(d) => (
          <>
            <Heading>Retention</Heading>
            <RowTable
              rows={d.retention}
              columns={[
                { label: "Data", width: "34%", render: (r) => <b style={{ fontSize: 13 }}>{r.data}</b> },
                { label: "Keep for", width: "22%", render: (r) => <SettingSelect ep={api.updateRetention} params={{ retentionId: r.id }} field="keep" value={r.keep} options={r.options} label={`Retention for ${r.data}`} /> },
                { label: "Why", width: "44%", render: (r) => <Text muted>{r.why}</Text> },
              ]}
            />
            <Box sx={{ display: "flex", alignItems: "center" }}><Box sx={{ flex: 1 }}><Heading>Legal holds</Heading></Box><Button startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setModal("hold"); }}>New hold</Button></Box>
            <RowTable
              rows={d.holds}
              columns={[
                { label: "Hold", width: "36%", render: (h) => <b style={{ fontSize: 13 }}>{h.hold}</b> },
                { label: "Covers", width: "22%", render: (h) => h.covers },
                { label: "Since", width: "18%", render: (h) => h.since },
                { label: "Requested by", width: "24%", render: (h) => h.requestedBy },
              ]}
            />
            <Search />
            {d.searches.length ? (
              <RowTable
                rows={d.searches}
                columns={[
                  { label: "Search", width: "30%", render: (s) => s.who },
                  { label: "Keywords", width: "25%", render: (s) => s.keywords },
                  { label: "Dates", width: "20%", render: (s) => s.dates },
                  { label: "Status", width: "25%", render: (s) => <StatusChip label={s.status} tone="warn" /> },
                ]}
              />
            ) : null}
            <Heading>Personal data requests (DPDP)</Heading>
            <RowTable
              rows={d.dsr}
              columns={[
                { label: "Request", width: "14%", render: (r) => <code style={{ fontSize: 13 }}>{r.id}</code> },
                { label: "Type", width: "12%", render: (r) => r.type },
                { label: "From", width: "30%", render: (r) => r.from },
                { label: "Received", width: "14%", render: (r) => r.received },
                { label: "Due", width: "14%", render: (r) => r.due },
                { label: "Status", width: "16%", render: (r) => <StatusChip label={r.status} /> },
              ]}
            />
            <Box sx={{ display: "flex", justifyContent: "flex-end" }}><Button variant="outlined" color="error" onClick={() => { setModal("erase"); }}>Erase a person’s data</Button></Box>
            {modal === "hold" ? <NewHold onClose={() => { setModal(null); }} /> : null}
            {modal === "erase" ? <Erase view={d} onClose={() => { setModal(null); }} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
