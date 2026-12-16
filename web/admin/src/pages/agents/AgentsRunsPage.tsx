// Agents › Runs & kill switch (/agents/runs).
// Data: agents.listRuns, agents.stopDepartment, agents.stopAgents2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { RunsRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsRuns: Column<RunsRow>[] = [
  { label: "Run", width: "10%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Agent", width: "20%", render: (r) => <RichCell text={r.agent} /> },
  { label: "Started", width: "14%", render: (r) => <RichCell text={r.started} /> },
  { label: "Trigger", width: "14%", render: (r) => <RichCell text={r.trigger} /> },
  { label: "Step", width: "22%", render: (r) => <RichCell text={r.step} /> },
  { label: "Cost", width: "8%", align: "right", render: (r) => <RichCell text={r.cost} /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
];

export default function AgentsRunsPage() {
  const qRuns = useApiQuery(api.listRuns);
  return (
    <Section>
      <PageHeader
        title={"Runs & kill switch"}
        subtitle={"Every agent run across the organisation. Stop one run, one agent, a department, or everything."}
        actions={
          <>
            <ActionButton ep={api.stopDepartment} label={"Stop a department"} />
            <ActionButton ep={api.stopAgents2} label={"Stop all agents"} variant="danger" />
          </>
        }
      />
      <DataTable query={qRuns} columns={colsRuns} />
    </Section>
  );
}
