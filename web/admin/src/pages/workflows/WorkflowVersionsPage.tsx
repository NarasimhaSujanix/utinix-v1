// Workflow › versions (/workflow/:id/versions).
// Data: workflows.getWorkflowVersions, workflows.listWorkflowVersions, workflows.restoreVersion.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { WorkflowVersionsRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  Inline,
  Loadable,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
  Tags,
} from "../../components";

export default function WorkflowVersionsPage() {
  const { id = "" } = useParams();
  const colsVersions: Column<WorkflowVersionsRow>[] = [
    { label: "Version", width: "12%", render: (r) => <RichCell text={r.version} /> },
    { label: "Published", width: "18%", render: (r) => <RichCell text={r.published} /> },
    { label: "By", width: "22%", render: (r) => <RichCell text={r.by} person={r.by} /> },
    { label: "What changed", width: "34%", render: (r) => <RichCell text={r.changed} /> },
    {
      label: "",
      width: "14%",
      render: (r) => (
        <Inline>
          <RichCell status={r.actions} />
          <ActionButton ep={api.restoreVersion} params={{ workflowId: id, id: r.id }} label={"Restore"} />
        </Inline>
      ),
    },
  ];
  const summary = useApiQuery(api.getWorkflowVersions, { workflowId: id });
  const qVersions = useApiQuery(api.listWorkflowVersions, { workflowId: id });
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
            <DataTable query={qVersions} columns={colsVersions} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
