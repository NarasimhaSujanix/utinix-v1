// Testing & release › Test sets (/quality/testsets).
// Data: quality.listTestsets, quality.draftQuestions.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/quality";
import { useApiQuery } from "../../api/hooks";
import type { TestsetsRow } from "../../api/types/quality";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsTestsets: Column<TestsetsRow>[] = [
  { label: "Test set", width: "32%", render: (r) => <RichCell text={r.testSet} bold /> },
  { label: "Assistant", width: "22%", render: (r) => <RichCell text={r.assistant} /> },
  { label: "Questions", width: "10%", align: "right", render: (r) => <RichCell text={r.questions} /> },
  { label: "Approved by", width: "18%", render: (r) => <RichCell text={r.approved} person={r.approved} /> },
  { label: "Updated", width: "8%", render: (r) => <RichCell text={r.updated} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function QualityTestsetsPage() {
  const qTestsets = useApiQuery(api.listTestsets);
  return (
    <Section>
      <PageHeader
        title={"Test sets"}
        subtitle={
          "Questions with expert-approved answers. The builder drafts questions from your documents for experts to approve."
        }
        actions={
          <>
            <ActionButton ep={api.draftQuestions} label={"Draft questions"} variant="primary" />
          </>
        }
      />
      <DataTable query={qTestsets} columns={colsTestsets} />
    </Section>
  );
}
