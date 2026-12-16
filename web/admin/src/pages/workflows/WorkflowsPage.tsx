// Workflows › All workflows (/workflows/all).
// Data: workflows.listAll, workflows.createWorkflow2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { AllRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import { ActionButton, DataTable, Inline, PageHeader, RichCell, Section, Text } from "../../components";

const colsAll: Column<AllRow>[] = [
  {
    label: "Workflow",
    width: "30%",
    render: (r) => <RichCell text={r.workflow} note={r.workflowNote} to={r.workflowLink} />,
  },
  { label: "Department", width: "11%", render: (r) => <RichCell text={r.department} /> },
  { label: "Owner", width: "15%", render: (r) => <RichCell text={r.owner} person={r.owner} to={r.ownerLink} /> },
  { label: "Starts from", width: "16%", render: (r) => <RichCell text={r.starts} /> },
  { label: "Runs (30d)", width: "9%", align: "right", render: (r) => <RichCell text={r.runs30d} /> },
  { label: "On time", width: "8%", align: "right", render: (r) => <RichCell text={r.time} /> },
  { label: "Status", width: "11%", render: (r) => <RichCell status={r.status} /> },
];

export default function WorkflowsPage() {
  const qAll = useApiQuery(api.listAll);
  return (
    <Section>
      <PageHeader
        title={"All workflows"}
        subtitle={"Every workflow, who owns it and how it is doing."}
        actions={
          <>
            <ActionButton ep={api.createWorkflow2} label={"New workflow"} variant="primary" />
          </>
        }
      />
      <Inline>
        <Text>{"All Live Pilot In review Draft"}</Text>
        <Text muted>{"8 workflows"}</Text>
      </Inline>
      <DataTable query={qAll} columns={colsAll} />
    </Section>
  );
}
