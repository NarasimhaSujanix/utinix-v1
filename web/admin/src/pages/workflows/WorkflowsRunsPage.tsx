// Workflows › Runs (/workflows/runs).
// Data: workflows.listRuns.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { RunsRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import { DataTable, Inline, PageHeader, RichCell, Section, Text } from "../../components";

const colsRuns: Column<RunsRow>[] = [
  { label: "Run", width: "9%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Workflow", width: "24%", render: (r) => <RichCell text={r.workflow} /> },
  { label: "Started by", width: "22%", render: (r) => <RichCell text={r.started} note={r.startedNote} /> },
  { label: "Now at", width: "21%", render: (r) => <RichCell text={r.now} /> },
  { label: "Due", width: "8%", render: (r) => <RichCell text={r.due} trend={r.dueTrend} /> },
  { label: "Status", width: "16%", render: (r) => <RichCell status={r.status} /> },
];

export default function WorkflowsRunsPage() {
  const qRuns = useApiQuery(api.listRuns);
  return (
    <Section>
      <PageHeader title={"Runs"} subtitle={"Every workflow run, where it is now and whether it will finish on time."} />
      <Inline>
        <Text>{"All Running Waiting Problems Completed"}</Text>
        <Text muted>{"9 runs"}</Text>
      </Inline>
      <DataTable query={qRuns} columns={colsRuns} />
    </Section>
  );
}
