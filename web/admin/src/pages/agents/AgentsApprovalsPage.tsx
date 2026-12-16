// Agents › Approvals (/agents/approvals).
// Data: agents.listApprovals, agents.remindApproval.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { ApprovalsRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { ActionButton, Callout, DataTable, Inline, PageHeader, RichCell, Section, Text } from "../../components";

const colsApprovals: Column<ApprovalsRow>[] = [
  { label: "Run", width: "10%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Agent", width: "18%", render: (r) => <RichCell text={r.agent} /> },
  { label: "Change waiting", width: "30%", render: (r) => <RichCell text={r.changeWaiting} /> },
  { label: "System", width: "14%", render: (r) => <RichCell text={r.system} /> },
  { label: "Who must approve", width: "18%", render: (r) => <RichCell text={r.mustApprove} /> },
  {
    label: "Waiting",
    width: "10%",
    render: (r) => (
      <Inline>
        <RichCell text={r.waiting} trend={r.waitingTrend} />
        <ActionButton ep={api.remindApproval} params={{ id: r.id }} label={"Remind"} />
      </Inline>
    ),
  },
];

export default function AgentsApprovalsPage() {
  const qApprovals = useApiQuery(api.listApprovals);
  return (
    <Section>
      <PageHeader
        title={"Approvals"}
        subtitle={
          "Changes agents have prepared and are waiting on people to approve. Owners approve in the workspace; you can remind or escalate."
        }
      />
      <DataTable query={qApprovals} columns={colsApprovals} />
      <Callout>
        <Text>{"Runs waiting more than 7 days are stopped automatically and the owner is told."}</Text>
      </Callout>
    </Section>
  );
}
