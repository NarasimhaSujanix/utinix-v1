// Workflows › Overview (/workflows/overview).
// Data: workflows.getOverviewSummary, workflows.listNeedsAttention, workflows.templates, workflows.createWorkflow.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { NeedsAttentionRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import {
  ActionButton,
  Breakdown,
  DataTable,
  Heading,
  Inline,
  Loadable,
  NavLink,
  PageHeader,
  Panel,
  RichCell,
  Section,
  Split,
  StatGrid,
  Text,
} from "../../components";

const colsNeedsAttention: Column<NeedsAttentionRow>[] = [
  { label: "Run", width: "13%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Workflow", width: "27%", render: (r) => <RichCell text={r.workflow} /> },
  { label: "What happened", width: "40%", render: (r) => <RichCell text={r.happened} /> },
  { label: "Status", width: "20%", render: (r) => <RichCell status={r.status} /> },
];

export default function WorkflowsOverviewPage() {
  const summary = useApiQuery(api.getOverviewSummary);
  const qNeedsAttention = useApiQuery(api.listNeedsAttention);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Workflows"}
              subtitle={
                "Fixed processes that mix people, connected systems, assistants and agents. Every step is set in advance, officers approve by designation, and AI only acts in the steps you allow."
              }
              actions={
                <>
                  <ActionButton ep={api.templates} label={"Templates"} />
                  <ActionButton ep={api.createWorkflow} label={"New workflow"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Split>
              <Section dense>
                <Heading>{"Needs attention"}</Heading>
                <DataTable query={qNeedsAttention} columns={colsNeedsAttention} />
                <Heading>{"On time, by workflow"}</Heading>
                <Panel>
                  <Breakdown items={d.timeWorkflow} />
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Workflows or agents?"}>
                  <Inline>
                    <Text>{"Use a"}</Text>
                    <Text bold>{"workflow"}</Text>
                    <Text>{"when the steps, approvers and deadlines are fixed by rule. Use an"}</Text>
                    <Text bold>{"agent"}</Text>
                    <Text>
                      {
                        "when the job needs judgement about what to do next. A workflow can call an agent as one step, and the agent keeps its own limits."
                      }
                    </Text>
                  </Inline>
                  <NavLink to={"/agents/overview"}>{"Agents"}</NavLink>
                </Panel>
                <Panel title={"Rules for every workflow"}>
                  <Text>{"Owner and version for every change; publishing needs a clean test run"}</Text>
                  <Text>{"Approvers chosen by designation from the starter’s office"}</Text>
                  <Text>{"Any change to a system needs an approval step first"}</Text>
                  <Text>{"Guardrails on every AI step; unsure results go to a person"}</Text>
                  <Text>{"Deadlines with reminders and escalation"}</Text>
                  <Text>{"Every step in the audit log"}</Text>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
