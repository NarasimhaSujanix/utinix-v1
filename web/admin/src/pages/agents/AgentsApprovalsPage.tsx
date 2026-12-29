// Agents › Approvals (/agents/approvals).
// Changes agents prepared that wait on people. Owners approve in the workspace; admins remind.
// Data: agents.listAgentApprovals, agents.remindAgentApproval.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import * as api from "../../api/endpoints/agents";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AgentApproval } from "../../api/types/agents";
import type { Column } from "../../components";
import { Callout, Loadable, NavLink, PageHeader, RowTable, Section, Text } from "../../components";

export default function AgentsApprovalsPage() {
  const q = useApiQuery(api.listAgentApprovals);
  const remind = useApiSend(api.remindAgentApproval);
  const cols: Column<AgentApproval & { id: string }>[] = [
    { label: "Run", width: "10%", render: (a) => <NavLink to={`/agentrun/${a.runId}`}>{a.runId}</NavLink> },
    { label: "Agent", width: "18%", render: (a) => a.agent },
    { label: "Change waiting", width: "30%", render: (a) => a.change },
    { label: "System", width: "14%", render: (a) => a.system },
    { label: "Who must approve", width: "18%", render: (a) => <Text>{a.approvers}</Text> },
    {
      label: "Waiting", width: "10%",
      render: (a) => (
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Box component="span" sx={{ fontSize: 13, color: a.overdue ? "error.main" : "inherit" }}>{a.waiting}</Box>
          <Button size="small" onClick={() => { remind.send({}, { params: { runId: a.runId }, done: (r) => r.message }); }}>Remind</Button>
        </Box>
      ),
    },
  ];
  return (
    <Section>
      <PageHeader title="Approvals" subtitle="Changes agents have prepared and are waiting on people to approve. Owners approve in the workspace; you can remind or escalate." />
      <Loadable query={q}>{(v) => <RowTable rows={v.items.map((a) => ({ ...a, id: a.runId }))} columns={cols} empty="Nothing waiting." />}</Loadable>
      <Callout>Runs waiting more than 7 days are stopped automatically and the owner is told.</Callout>
    </Section>
  );
}
