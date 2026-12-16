// Agents › Overview (/agents/overview).
// Data: agents.getOverviewSummary, agents.listRunningNow, agents.autonomyPolicy, agents.stopAgents, agents.stopRunningNow.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { RunningNowRow } from "../../api/types/agents";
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

const colsRunningNow: Column<RunningNowRow>[] = [
  { label: "Run", width: "14%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Agent", width: "26%", render: (r) => <RichCell text={r.agent} /> },
  {
    label: "Current step",
    width: "34%",
    render: (r) => <RichCell text={r.currentStep} status={r.currentStepStatus} />,
  },
  { label: "Progress", width: "14%", render: (r) => <RichCell pct={r.progressPct} /> },
  {
    label: "",
    width: "12%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.stopRunningNow} params={{ id: r.id }} label={"Stop"} />
      </Inline>
    ),
  },
];

export default function AgentsOverviewPage() {
  const summary = useApiQuery(api.getOverviewSummary);
  const qRunningNow = useApiQuery(api.listRunningNow);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Agents"}
              subtitle={
                "Agents finish multi-step jobs for staff: they plan, use connected systems as the person who started them, and stop for approval before changing anything. Here you set how far each may go."
              }
              actions={
                <>
                  <ActionButton ep={api.autonomyPolicy} label={"Autonomy policy"} />
                  <ActionButton ep={api.stopAgents} label={"Stop all agents"} variant="danger" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Split>
              <Section dense>
                <Heading>{"Running now"}</Heading>
                <DataTable query={qRunningNow} columns={colsRunningNow} />
                <Heading>{"Agents by autonomy level"}</Heading>
                <Panel>
                  <Breakdown items={d.agentsAutonomyLevel} />
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Stopped by limits and guardrails"}>
                  <Inline>
                    <Text bold>{"RTI reply"}</Text>
                    <Text>{"· Hit the step limit (40)"}</Text>
                    <Text muted>{"R-2286 · Dec 11 10:15"}</Text>
                  </Inline>
                  <Inline>
                    <Text bold>{"Attendance reconciliation"}</Text>
                    <Text>{"· Tool result held: hidden instructions"}</Text>
                    <Text muted>{"R-2285 · Dec 10 16:00"}</Text>
                  </Inline>
                  <NavLink to={"/agents/runs"}>{"All runs"}</NavLink>
                </Panel>
                <Panel title={"Rules for every agent"}>
                  <Text>{"Runs as the person who started it, or a named service identity"}</Text>
                  <Text>{"Only tools on its allow-list"}</Text>
                  <Text>{"Changes wait for approval unless policy allows"}</Text>
                  <Text>{"Limits on steps, time, cost and records"}</Text>
                  <Text>{"Tool results scanned for hidden instructions"}</Text>
                  <Text>{"Every step in the audit log and SIEM"}</Text>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
