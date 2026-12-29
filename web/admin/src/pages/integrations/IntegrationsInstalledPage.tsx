// Integrations › Connectors (/integrations/installed): connect a system once, Utinix finds its tools,
// then give it to assistants or people and they just ask. A connector row opens its page; a system
// that makes no tools (sign-in, knowledge source, log export) opens its panel: renew an expired
// token, test, disable or enable.
// Data: connectors.listConnectors, integrations.getInstalledSystem, integrations.connectorAction.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as capi from "../../api/endpoints/connectors";
import * as api from "../../api/endpoints/integrations";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Callout, Columns, Heading, KeyValues, Loadable, NavButton, PageHeader, Panel, RowTable, Section, SidePanel, StatGrid, StatusChip, Text } from "../../components";
import { ConnBox } from "./connectorParts";
import { Initials } from "./integrationParts";

function ConnectorPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getInstalledSystem, { connectorId: id });
  const send = useApiSend(api.connectorAction);
  const act = (action: "renew" | "test" | "disable" | "enable") => { send.send({ action }, { params: { connectorId: id }, done: (r) => r.message }); };
  const c = q.data?.row;
  return (
    <SidePanel
      open
      onClose={onClose}
      title={c?.name ?? "Connector"}
      sub={c?.category}
      icon={c ? <Initials name={c.name} size={40} /> : undefined}
      footer={c ? (
        <>
          {c.health === "Token expired" ? <Button variant="contained" onClick={() => { act("renew"); }}>Renew token</Button> : <Button variant="outlined" disabled={c.health === "Disabled"} onClick={() => { act("test"); }}>Test connection</Button>}
          <Box sx={{ flex: 1 }} />
          {c.health === "Disabled" ? <Button onClick={() => { act("enable"); }}>Enable</Button> : <Button color="error" onClick={() => { act("disable"); }}>Disable</Button>}
        </>
      ) : undefined}
    >
      <Loadable query={q}>
        {(d) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={d.row.health} /><Text muted>Sync: {d.row.sync}</Text></Box>
            {d.problem ? <Callout severity="error">{d.problem}</Callout> : null}
            <KeyValues items={d.details} />
            <Heading>Available to</Heading>
            <Box sx={{ display: "flex", gap: 0.75, flexWrap: "wrap" }}>{d.availableTo.map((g) => <StatusChip key={g} label={g} tone="sec" />)}</Box>
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

const STEPS: [string, string][] = [
  ["1 · Connect", "Tools are found automatically. Read tools are on, writes ask the person first, risky ones stay off."],
  ["2 · Give", "To an assistant (everyone who has it gets the tools) or to all staff, groups or people for their own chats."],
  ["3 · Just ask", "Nothing to set up in chat. Every call runs as the person asking and is recorded."],
];

export default function IntegrationsInstalledPage() {
  const q = useApiQuery(capi.listConnectors);
  const nav = useNavigate();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader
        title="Connectors"
        subtitle="Connect a system once. Utinix finds what it can do and makes the tools. Then give it to assistants or people, and they just ask."
        actions={<><NavButton to="/integrations/custom" label="Custom MCP" icon="code" /><NavButton to="/integrations/catalog" label="Add connector" icon="plus" variant="primary" /></>}
      />
      <Columns cols={3}>{STEPS.map(([t, n]) => <Panel key={t}><b style={{ fontSize: 13 }}>{t}</b><Text muted>{n}</Text></Panel>)}</Columns>
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            {d.newTools.count ? <Callout><b>{d.newTools.count} new tool{d.newTools.count === 1 ? "" : "s"} waiting for review.</b> {d.newTools.connectors.join(", ")}. New tools stay off until you turn them on.</Callout> : null}
            <RowTable
              rows={d.items}
              onRowClick={(c) => { if (c.connectorId) void nav(`/integrations/c/${c.connectorId}`); else if (c.installedId) setOpen(c.installedId); }}
              rowLabel={(c) => `Open ${c.name}`}
              columns={[
                { label: "Connector", width: "24%", render: (c) => <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>{c.short ? <ConnBox short={c.short} /> : <Initials name={c.name} />}<b style={{ fontSize: 13 }}>{c.name}</b>{c.mcp ? <StatusChip label="MCP" tone="mut" /> : null}</Box> },
                { label: "Tools", width: "16%", render: (c) => <Box sx={{ display: "flex", gap: 0.5, alignItems: "center" }}><Text muted={!c.connectorId}>{c.tools}</Text>{c.hasNewTools ? <StatusChip label="New" tone="warn" /> : null}</Box> },
                { label: "Runs as", width: "22%", render: (c) => <Text>{c.runsAs}</Text> },
                { label: "Given to", width: "26%", render: (c) => <Text muted={c.givenTo === "Not given yet" || c.givenTo === "—"}>{c.givenTo}</Text> },
                { label: "Health", width: "12%", render: (c) => <StatusChip label={c.health} /> },
              ]}
            />
          </>
        )}
      </Loadable>
      {open ? <ConnectorPanel id={open} onClose={() => { setOpen(null); }} /> : null}
    </Section>
  );
}
