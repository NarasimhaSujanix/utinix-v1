// Agents › Agent audit (/agents/audit).
// Data: agents.listAudit, agents.exportAction.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { AuditRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsAudit: Column<AuditRow>[] = [
  { label: "Time", width: "12%", render: (r) => <RichCell text={r.time} code /> },
  { label: "Run", width: "9%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Agent", width: "16%", render: (r) => <RichCell text={r.agent} /> },
  { label: "Step", width: "25%", render: (r) => <RichCell text={r.step} /> },
  { label: "System", width: "13%", render: (r) => <RichCell text={r.system} /> },
  { label: "As", width: "12%", render: (r) => <RichCell text={r.as} /> },
  { label: "Result", width: "13%", render: (r) => <RichCell status={r.result} /> },
];

export default function AgentsAuditPage() {
  const qAudit = useApiQuery(api.listAudit);
  return (
    <Section>
      <PageHeader
        title={"Agent audit"}
        subtitle={
          "Every step every agent took: what it read, what it changed, as whom, and who approved it. Kept 180 days and sent to your SIEM."
        }
        actions={
          <>
            <ActionButton ep={api.exportAction} label={"Export"} />
          </>
        }
      />
      <DataTable query={qAudit} columns={colsAudit} />
    </Section>
  );
}
