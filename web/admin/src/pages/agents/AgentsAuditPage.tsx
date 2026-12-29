// Agents › Agent audit (/agents/audit).
// Every step every agent took: what it read or changed, as whom, and the result.
// Data: agents.listAgentAudit, agents.exportAgentAudit.
import Button from "@mui/material/Button";
import * as api from "../../api/endpoints/agents";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AgentAuditRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { Icon, Loadable, NavLink, PageHeader, RowTable, Section, StatusChip } from "../../components";

const cols: Column<AgentAuditRow & { id: string }>[] = [
  { label: "Time", width: "12%", render: (r) => <code>{r.time}</code> },
  { label: "Run", width: "9%", render: (r) => <NavLink to={`/agentrun/${r.runId}`}>{r.runId}</NavLink> },
  { label: "Agent", width: "16%", render: (r) => r.agent },
  { label: "Step", width: "25%", render: (r) => r.step },
  { label: "System", width: "13%", render: (r) => r.system },
  { label: "As", width: "12%", render: (r) => r.as },
  { label: "Result", width: "13%", render: (r) => <StatusChip label={r.result} /> },
];

export default function AgentsAuditPage() {
  const q = useApiQuery(api.listAgentAudit);
  const exp = useApiSend(api.exportAgentAudit);
  return (
    <Section>
      <PageHeader
        title="Agent audit"
        subtitle="Every step every agent took: what it read, what it changed, as whom, and who approved it. Kept 180 days and sent to your SIEM."
        actions={<Button startIcon={<Icon name="dl" fontSize="small" />} loading={exp.pending} onClick={() => { exp.send({}, { done: (r) => r.message }); }}>Export</Button>}
      />
      <Loadable query={q}>{(v) => <RowTable rows={v.items.map((r, i) => ({ ...r, id: String(i) }))} columns={cols} />}</Loadable>
    </Section>
  );
}
