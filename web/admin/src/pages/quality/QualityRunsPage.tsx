// Testing & release › Evaluation runs (/quality/runs).
// Data: quality.listRuns, quality.startRun.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/quality";
import { useApiQuery } from "../../api/hooks";
import type { RunsRow } from "../../api/types/quality";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsRuns: Column<RunsRow>[] = [
  { label: "Run", width: "30%", render: (r) => <RichCell text={r.run} bold /> },
  { label: "Date", width: "12%", render: (r) => <RichCell text={r.date} /> },
  { label: "Correct", width: "12%", align: "right", render: (r) => <RichCell text={r.correct} /> },
  { label: "Leaks", width: "10%", align: "right", render: (r) => <RichCell text={r.leaks} /> },
  { label: "Summary", width: "36%", render: (r) => <RichCell text={r.summary} /> },
];

export default function QualityRunsPage() {
  const qRuns = useApiQuery(api.listRuns);
  return (
    <Section>
      <PageHeader
        title={"Evaluation runs"}
        subtitle={"Every run with plain-language scorecards the business owner can read."}
        actions={
          <>
            <ActionButton ep={api.startRun} label={"Start a run"} variant="primary" />
          </>
        }
      />
      <DataTable query={qRuns} columns={colsRuns} />
    </Section>
  );
}
