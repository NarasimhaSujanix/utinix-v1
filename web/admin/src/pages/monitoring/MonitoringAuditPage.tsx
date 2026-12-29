// Monitoring & audit › Audit log (/monitoring/audit): sign-ins, admin changes, tool calls and
// decisions. A row opens the full record. Data: monitoring.listAudit, monitoring.getAuditEvent,
// monitoring.siemStatus, monitoring.exportAudit.
import Box from "@mui/material/Box";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, CodeBlock, FilterField, Icon, KeyValues, Loadable, PageHeader, PersonAvatar, RowTable, Section, SidePanel, Text } from "../../components";

const RANGES = ["Last 7 days", "Last 30 days", "Last 180 days"];

function EventPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getAuditEvent, { eventId: id });
  return (
    <SidePanel open onClose={onClose} title={q.data?.row.event ?? "Audit record"} sub={q.data?.row.time}>
      <Loadable query={q}>
        {({ row, record }) => (
          <>
            <KeyValues items={[{ label: "Actor", value: row.actorName }, { label: "Target", value: row.target }, { label: "IP address", value: row.ip }, { label: "Clock source", value: "NIC time server" }, { label: "Stored", value: "India · retained 180 days" }]} />
            <CodeBlock>{record}</CodeBlock>
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

export default function MonitoringAuditPage() {
  const [q, setQ] = useState("");
  const [range, setRange] = useState(RANGES[0] ?? "");
  const list = useApiQuery(api.listAudit, undefined, { q, range }, { keepPrevious: true });
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader
        title="Audit log"
        subtitle="Every sign-in, admin change, tool call and decision. Kept 180 days in India, clocks synced to NIC time, sent to your security monitoring."
        actions={<><ActionButton ep={api.siemStatus} label="SIEM status" icon="act" /><ActionButton ep={api.exportAudit} label="Export" icon="dl" variant="primary" /></>}
      />
      <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap" }}>
        <FilterField value={q} onChange={setQ} placeholder="Search actor, event or target" />
        <TextField select size="small" value={range} onChange={(e) => { setRange(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Range" } }} sx={{ minWidth: 160 }}>{RANGES.map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}</TextField>
      </Box>
      <Loadable query={list}>
        {(d) => (
          <RowTable
            rows={d.items}
            empty="No records match."
            onRowClick={(r) => { setOpen(r.id); }}
            rowLabel={(r) => `Open ${r.event} at ${r.time}`}
            columns={[
              { label: "Time", width: "13%", render: (r) => <Text>{r.time}</Text> },
              { label: "Actor", width: "20%", render: (r) => <Box sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}>{r.system ? <Icon name="server" fontSize="small" /> : <PersonAvatar name={r.actorName} size={24} />}{r.actorName}</Box> },
              { label: "Event", width: "20%", render: (r) => <code style={{ fontSize: 13 }}>{r.event}</code> },
              { label: "Target", width: "35%", render: (r) => <Text>{r.target}</Text> },
              { label: "IP", width: "12%", render: (r) => <Text muted>{r.ip}</Text> },
            ]}
          />
        )}
      </Loadable>
      {open ? <EventPanel id={open} onClose={() => { setOpen(null); }} /> : null}
    </Section>
  );
}
