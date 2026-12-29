// Agents › Connectors (/agents/tools): which connectors each agent may use, and which writes level
// 3–4 agents may run without asking their owner. Agents only get tools that are on for everyone;
// risky tools always ask. Data: connectors.getAgentConnectors, connectors.updateTool.
import Switch from "@mui/material/Switch";
import * as api from "../../api/endpoints/connectors";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Callout, Heading, Loadable, NavLink, PageHeader, RowTable, Section, StatusChip, Text } from "../../components";

export default function AgentsToolsPage() {
  const q = useApiQuery(api.getAgentConnectors);
  const send = useApiSend(api.updateTool);
  return (
    <Section>
      <PageHeader title="Agent connectors" subtitle="Agents get connectors the same way assistants do, and run with their owner’s access. Read tools just run. Writes stop for the owner’s approval, unless the tool is marked below and the agent is level 3 or 4. Risky tools never run unattended." />
      <Loadable query={q}>
        {(v) => (
          <>
            <RowTable
              rows={v.agents}
              columns={[
                { label: "Agent", width: "28%", render: (a) => <NavLink to={`/agent/${a.id}`}>{a.name}</NavLink> },
                { label: "Level", width: "12%", render: (a) => <StatusChip label={`L${String(a.level)}`} tone={a.level >= 3 ? "sec" : "pri"} /> },
                { label: "Owner", width: "18%", render: (a) => a.owner },
                { label: "Connectors", width: "42%", render: (a) => <Text muted={a.connectors === "—"}>{a.connectors}</Text> },
              ]}
            />
            <Heading>Writes agents may run unattended</Heading>
            <Text muted>Level 3–4 agents may run these without asking their owner, within the daily limit. Everything else asks first. Risky tools never run unattended.</Text>
            <RowTable
              rows={v.writes}
              columns={[
                { label: "Tool", width: "34%", render: (t) => <b style={{ fontSize: 13 }}>{t.name}</b> },
                { label: "Connector", width: "30%", render: (t) => <NavLink to={`/integrations/c/${t.connectorId}`}>{t.connector}</NavLink> },
                { label: "Daily limit", width: "16%", align: "right", render: (t) => t.limit },
                { label: "Unattended", width: "20%", align: "right", render: (t) => <Switch size="small" checked={t.unattended} onChange={() => { send.send({ unattended: !t.unattended }, { params: { connectorId: t.connectorId, toolId: t.id }, done: (r) => r.message }); }} slotProps={{ input: { "aria-label": `Unattended ${t.name}` } }} /> },
              ]}
            />
          </>
        )}
      </Loadable>
      <Callout>The tighter of this and the agent’s autonomy level always applies. Tools themselves are switched on and off on each <NavLink to="/integrations/installed">connector’s page</NavLink>.</Callout>
    </Section>
  );
}
