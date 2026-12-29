// Integrations › Approval queue (/integrations/approvals): writes the assistants prepared that the
// requester could not approve themselves. Data: integrations.listApprovals, integrations.decideApproval.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import * as api from "../../api/endpoints/integrations";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ApprovalItem } from "../../api/types/integrations";
import { Icon, Loadable, PageHeader, Panel, Section, StatusChip, Text } from "../../components";

function Approval({ a }: { a: ApprovalItem }) {
  const send = useApiSend(api.decideApproval);
  const decide = (decision: "approve" | "reject") => { send.send({ decision }, { params: { approvalId: a.id }, done: (r) => r.message }); };
  return (
    <Panel outlined>
      <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}><b style={{ flex: 1 }}>{a.action}</b><StatusChip label={a.system} tone="mut" /><Text muted>{a.when}</Text></Box>
      <Text muted>Requested by {a.requestedBy} through <b>{a.assistant}</b></Text>
      <Box sx={{ p: 1.25, borderRadius: 2, bgcolor: "action.hover", fontSize: 13 }}>{a.preview}</Box>
      <Box sx={{ display: "flex", gap: 1, justifyContent: "flex-end" }}>
        <Button disabled={send.pending} onClick={() => { decide("reject"); }}>Reject</Button>
        <Button variant="contained" startIcon={<Icon name="check" fontSize="small" />} disabled={send.pending} onClick={() => { decide("approve"); }}>Approve</Button>
      </Box>
    </Panel>
  );
}

export default function IntegrationsApprovalsPage() {
  const q = useApiQuery(api.listApprovals);
  return (
    <Section>
      <PageHeader title="Approval queue" subtitle="Writes the assistants prepared. The person who asked approves first; anything they cannot approve comes here." />
      <Loadable query={q}>
        {(d) => (d.items.length ? <>{d.items.map((a) => <Approval key={a.id} a={a} />)}</> : (
          <Panel outlined><Box sx={{ textAlign: "center", py: 3 }}><Icon name="check" /><Text muted>Nothing waiting. Every action has been decided.</Text></Box></Panel>
        ))}
      </Loadable>
    </Section>
  );
}
