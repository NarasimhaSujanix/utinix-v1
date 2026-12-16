// Agent › overview (/agent/:id).
// Data: agents.getAgentOverview, agents.updateAgentSettings, agents.listAgentRecentRuns, agents.pause, agents.stopRuns.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { AgentRecentRunsRow } from "../../api/types/agents";
import type { Column } from "../../components";
import {
  ActionButton,
  Breakdown,
  Crumbs,
  DataTable,
  Heading,
  Inline,
  ItemList,
  KeyValues,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingCheck,
  SettingRow,
  Split,
  Text,
} from "../../components";

const colsRecentRuns: Column<AgentRecentRunsRow>[] = [
  { label: "Run", width: "20%", render: (r) => <RichCell text={r.run} to={r.runLink} /> },
  { label: "Started", width: "24%", render: (r) => <RichCell text={r.started} /> },
  { label: "Step", width: "36%", render: (r) => <RichCell text={r.step} /> },
  { label: "Status", width: "20%", render: (r) => <RichCell status={r.status} /> },
];

export default function AgentOverviewPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getAgentOverview, { agentId: id });
  const qRecentRuns = useApiQuery(api.listAgentRecentRuns, { agentId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Agents", to: "/agents/registry" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton ep={api.pause} params={{ agentId: id }} label={"Pause"} />
                  <ActionButton ep={api.stopRuns} params={{ agentId: id }} label={"Stop runs"} variant="danger" />
                </>
              }
            />
            <ItemList items={d.items} />
            <Split>
              <Section dense>
                <Panel title={"Tools"}>
                  <Inline>{d.text ? <Text>{d.text}</Text> : null}</Inline>
                </Panel>
                <Panel title={"Release check"}>
                  <Breakdown items={d.releaseCheck} />
                  <Inline>{d.text2 ? <Text muted>{d.text2}</Text> : null}</Inline>
                </Panel>
                <Heading>{"Recent runs"}</Heading>
                <DataTable query={qRecentRuns} columns={colsRecentRuns} />
              </Section>
              <Section dense>
                <Panel title={"Autonomy"}>
                  <SettingRow label={"L1 · Suggest"}>
                    <SettingCheck
                      ep={api.updateAgentSettings}
                      params={{ agentId: id }}
                      field="l1Suggest"
                      value={d.settings?.l1Suggest}
                      label={"L1 · Suggest"}
                    />
                  </SettingRow>
                  <SettingRow label={"L2 · Approve each action"}>
                    <SettingCheck
                      ep={api.updateAgentSettings}
                      params={{ agentId: id }}
                      field="l2ApproveEachAction"
                      value={d.settings?.l2ApproveEachAction}
                      label={"L2 · Approve each action"}
                    />
                  </SettingRow>
                  <SettingRow label={"L3 · Approve the plan"}>
                    <SettingCheck
                      ep={api.updateAgentSettings}
                      params={{ agentId: id }}
                      field="l3ApprovePlan"
                      value={d.settings?.l3ApprovePlan}
                      label={"L3 · Approve the plan"}
                    />
                  </SettingRow>
                  <SettingRow label={"L4 · Scheduled, within limits"}>
                    <SettingCheck
                      ep={api.updateAgentSettings}
                      params={{ agentId: id }}
                      field="l4ScheduledWithinLimits"
                      value={d.settings?.l4ScheduledWithinLimits}
                      label={"L4 · Scheduled, within limits"}
                    />
                  </SettingRow>
                </Panel>
                <Panel title={"Last 30 days"}>
                  <KeyValues items={d.last30DaysDetails} />
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
