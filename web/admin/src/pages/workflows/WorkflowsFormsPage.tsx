// Workflows › Start forms (/workflows/forms).
// Data: workflows.listForms.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { FormsRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import { DataTable, PageHeader, RichCell, Section } from "../../components";

const colsForms: Column<FormsRow>[] = [
  { label: "Form", width: "28%", render: (r) => <RichCell text={r.form} status={r.formStatus} to={r.formLink} /> },
  { label: "Workflow", width: "24%", render: (r) => <RichCell text={r.workflow} to={r.workflowLink} /> },
  { label: "Fields", width: "24%", render: (r) => <RichCell text={r.fields} /> },
  { label: "Who can start", width: "14%", render: (r) => <RichCell text={r.canStart} /> },
  { label: "Started (30d)", width: "10%", align: "right", render: (r) => <RichCell text={r.started30d} /> },
];

export default function WorkflowsFormsPage() {
  const qForms = useApiQuery(api.listForms);
  return (
    <Section>
      <PageHeader
        title={"Start forms"}
        subtitle={
          "Forms staff see in the workspace and mobile app under Tasks → Start. Submitting one starts its workflow."
        }
      />
      <DataTable query={qForms} columns={colsForms} />
    </Section>
  );
}
