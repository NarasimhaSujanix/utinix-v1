// Workflows › Tasks with people (/workflows/tasks).
// Data: workflows.getTasksSummary, workflows.listTasks, workflows.remind, workflows.remindTask, workflows.reassignTask.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { TasksRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import {
  ActionButton,
  Callout,
  DataTable,
  Inline,
  Loadable,
  PageHeader,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsTasks: Column<TasksRow>[] = [
  { label: "Task", width: "24%", render: (r) => <RichCell text={r.task} note={r.taskNote} bold /> },
  { label: "Run", width: "9%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  {
    label: "Assigned to",
    width: "30%",
    render: (r) => <RichCell text={r.assigned} note={r.assignedNote} person={r.assigned} to={r.assignedLink} />,
  },
  { label: "Due", width: "10%", render: (r) => <RichCell text={r.due} trend={r.dueTrend} /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
  {
    label: "",
    width: "15%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.remindTask} params={{ id: r.id }} label={"Remind"} />
        <ActionButton ep={api.reassignTask} params={{ id: r.id }} label={"Reassign"} />
      </Inline>
    ),
  },
];

export default function WorkflowsTasksPage() {
  const summary = useApiQuery(api.getTasksSummary);
  const qTasks = useApiQuery(api.listTasks);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Tasks with people"}
              subtitle={
                "Steps waiting on an officer: approvals, inspections and reviews. People act on them in the workspace or the mobile app; you can remind or reassign."
              }
              actions={
                <>
                  <ActionButton ep={api.remind} label={"Remind all"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qTasks} columns={colsTasks} />
            <Callout>
              <Text>
                {
                  "Deadlines come from each step. When one passes, the task is escalated one level up the starter’s office hierarchy and the owner is told."
                }
              </Text>
            </Callout>
          </>
        )}
      </Loadable>
    </Section>
  );
}
