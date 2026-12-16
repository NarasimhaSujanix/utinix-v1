// Workflow › runs (/workflow/:id/runs).
// Data: workflows.getWorkflowRuns, workflows.listWorkflowRuns.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { WorkflowRunsRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import { Crumbs, DataTable, Loadable, PageHeader, PageTabs, RichCell, Section, Tags } from "../../components";

const colsRuns: Column<WorkflowRunsRow>[] = [
  { label: "Run", width: "12%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Started", width: "20%", render: (r) => <RichCell text={r.started} /> },
  { label: "Started by", width: "30%", render: (r) => <RichCell text={r.started2} /> },
  { label: "Due", width: "12%", render: (r) => <RichCell text={r.due} /> },
  { label: "Status", width: "26%", render: (r) => <RichCell status={r.status} /> },
];

export default function WorkflowRunsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getWorkflowRuns, { workflowId: id });
  const qRuns = useApiQuery(api.listWorkflowRuns, { workflowId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Workflows", to: "/workflows/all" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={<>{d.badges ? <Tags items={d.badges} /> : null}</>}
            />
            <PageTabs tabs={[]} />
            <DataTable query={qRuns} columns={colsRuns} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
