// Integrations › All tools (/integrations/tools): every tool from every connector in one list.
// Switching a tool off here stops it everywhere at once. Filters by kind and connector, and search.
// Data: connectors.listTools, connectors.updateTool.
import Box from "@mui/material/Box";
import MenuItem from "@mui/material/MenuItem";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/connectors";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ToolListRow } from "../../api/types/connectors";
import { ConfirmDialog, FilterField, Loadable, NavLink, PageHeader, RowTable, SegmentFilter, Section, StatusChip, Text } from "../../components";
import { KindChip } from "./connectorParts";

export default function IntegrationsToolsPage() {
  const [kind, setKind] = useState("All");
  const [connector, setConnector] = useState("All connectors");
  const [q, setQ] = useState("");
  const query = useApiQuery(api.listTools, undefined, { kind, connector, q }, { keepPrevious: true });
  const send = useApiSend(api.updateTool);
  const [risky, setRisky] = useState<ToolListRow | null>(null);
  const toggle = (t: ToolListRow) => {
    if (!t.on && t.kind === "risky") { setRisky(t); return; }
    send.send({ on: !t.on }, { params: { connectorId: t.connectorId, toolId: t.id }, done: (r) => r.message });
  };
  return (
    <Section>
      <PageHeader title="All tools" subtitle="Every tool from every connector in one list. Switching a tool off here stops it everywhere at once." />
      <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap", alignItems: "center" }}>
        <SegmentFilter label="Kind" options={["All", "Read", "Write", "Risky", "New"]} value={kind} onChange={setKind} />
        <Loadable query={query}>
          {(d) => (
            <TextField select size="small" label="Connector" value={connector} onChange={(e) => { setConnector(e.target.value); }} sx={{ minWidth: 220 }}>
              {["All connectors", ...d.connectors].map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}
            </TextField>
          )}
        </Loadable>
        <FilterField value={q} onChange={setQ} placeholder="Search tools" />
      </Box>
      <Loadable query={query}>
        {(d) => (
          <RowTable
            rows={d.items}
            empty="No tool matches."
            columns={[
              { label: "Tool", width: "28%", render: (t) => <Box><b style={{ fontSize: 13 }}>{t.name}</b>{t.fresh && !t.on ? <> <StatusChip label="New" tone="warn" /></> : null}</Box> },
              { label: "Connector", width: "18%", render: (t) => <NavLink to={`/integrations/c/${t.connectorId}`}>{t.connectorName}</NavLink> },
              { label: "Kind", width: "9%", render: (t) => <KindChip kind={t.kind} /> },
              { label: "What happens", width: "20%", render: (t) => <Text>{t.rule}</Text> },
              { label: "Given to", width: "17%", render: (t) => <Text muted={t.givenTo === "—"}>{t.givenTo}</Text> },
              { label: "On", width: "8%", align: "right", render: (t) => <Switch size="small" checked={t.on} onChange={() => { toggle(t); }} slotProps={{ input: { "aria-label": `${t.name} on` } }} /> },
            ]}
          />
        )}
      </Loadable>
      <ConfirmDialog open={risky !== null} danger={false} title={`Turn on ${risky?.name ?? ""}?`} text="This tool can change or remove records. It will always ask the person first, and agents can never run it unattended." confirm="Turn on" onClose={() => { setRisky(null); }} onConfirm={() => { if (risky) send.send({ on: true }, { params: { connectorId: risky.connectorId, toolId: risky.id }, done: (r) => r.message }); setRisky(null); }} />
    </Section>
  );
}
