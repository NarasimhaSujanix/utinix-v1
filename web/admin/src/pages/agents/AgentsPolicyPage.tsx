// Agents › Autonomy policy (/agents/policy).
// Data: agents.getPolicySummary, agents.updatePolicySettings, agents.listPolicy, agents.listHighestLevelPerDepartment, agents.updateHighestLevelPerDepartment, agents.savePolicy.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { HighestLevelPerDepartmentRow, PolicyRow } from "../../api/types/agents";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Heading,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingCheck,
  SettingInput,
  SettingRow,
  Text,
} from "../../components";

const colsPolicy: Column<PolicyRow>[] = [
  { label: "Level", width: "22%", render: (r) => <RichCell status={r.level} /> },
  { label: "What the agent may do", width: "48%", render: (r) => <RichCell text={r.agentMayDo} /> },
  { label: "Before an agent reaches it", width: "30%", render: (r) => <RichCell text={r.beforeAgentReaches} /> },
];

const colsHighestLevelPerDepartment: Column<HighestLevelPerDepartmentRow>[] = [
  { label: "Department", width: "28%", render: (r) => <RichCell text={r.department} /> },
  {
    label: "L1",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateHighestLevelPerDepartment}
        params={{ id: r.id }}
        field="l1"
        value={r.l1}
        label={"L1"}
      />
    ),
  },
  {
    label: "L2",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateHighestLevelPerDepartment}
        params={{ id: r.id }}
        field="l2"
        value={r.l2}
        label={"L2"}
      />
    ),
  },
  {
    label: "L3",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateHighestLevelPerDepartment}
        params={{ id: r.id }}
        field="l3"
        value={r.l3}
        label={"L3"}
      />
    ),
  },
  {
    label: "L4",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateHighestLevelPerDepartment}
        params={{ id: r.id }}
        field="l4"
        value={r.l4}
        label={"L4"}
      />
    ),
  },
];

export default function AgentsPolicyPage() {
  const summary = useApiQuery(api.getPolicySummary);
  const qPolicy = useApiQuery(api.listPolicy);
  const qHighestLevelPerDepartment = useApiQuery(api.listHighestLevelPerDepartment);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Autonomy policy"}
              subtitle={
                "How far agents may act on their own, per department. Owners can choose a lower level; higher levels need IT approval and a clean test record."
              }
              actions={
                <>
                  <ActionButton ep={api.savePolicy} label={"Save policy"} variant="primary" />
                </>
              }
            />
            <DataTable query={qPolicy} columns={colsPolicy} />
            <Heading>{"Highest level per department"}</Heading>
            <DataTable query={qHighestLevelPerDepartment} columns={colsHighestLevelPerDepartment} />
            <Columns cols={2}>
              <Panel title={"Default limits per run"}>
                <SettingRow label={"Steps"} note={"Run stops when reached"}>
                  <SettingInput ep={api.updatePolicySettings} field="steps" value={d.settings.steps} label={"Steps"} />
                </SettingRow>
                <SettingRow label={"Time"} note={"Minutes of work"}>
                  <SettingInput ep={api.updatePolicySettings} field="time" value={d.settings.time} label={"Time"} />
                </SettingRow>
                <SettingRow label={"Model cost"} note={"₹ per run, from the department budget"}>
                  <SettingInput
                    ep={api.updatePolicySettings}
                    field="modelCost"
                    value={d.settings.modelCost}
                    label={"Model cost"}
                  />
                </SettingRow>
                <SettingRow label={"Records changed"} note={"Above this, a second approver is needed"}>
                  <SettingInput
                    ep={api.updatePolicySettings}
                    field="recordsChanged"
                    value={d.settings.recordsChanged}
                    label={"Records changed"}
                  />
                </SettingRow>
              </Panel>
              <Panel title={"Never allowed, at any level"}>
                <ItemList items={d.neverAllowedAnyLevel} />
                <Text muted>
                  {"Locked by the platform. Changing this list needs two security admins and a new release."}
                </Text>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
