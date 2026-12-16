// Workflow › settings (/workflow/:id/settings).
// Data: workflows.getWorkflowSettings, workflows.updateWorkflowSettings, workflows.change, workflows.transfer.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Crumbs,
  Inline,
  Loadable,
  NavButton,
  NavLink,
  PageHeader,
  PageTabs,
  Panel,
  PersonAvatar,
  Section,
  SettingRow,
  SettingSelect,
  SettingSwitch,
  Tags,
  Text,
} from "../../components";

export default function WorkflowSettingsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getWorkflowSettings, { workflowId: id });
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
            <Columns cols={2}>
              <Panel title={"Starting"}>
                <Inline>
                  <Text bold>{"Who can start it"}</Text>
                  <Text muted>{"Call centre, consumer portal, workspace form"}</Text>
                  <NavButton to={"/access/groups"} label={"Groups"} />
                </Inline>
                <Inline>
                  <Text bold>{"Start form"}</Text>
                  <Text muted>{"Shown in the workspace and mobile app"}</Text>
                  <NavButton to={"/workflows/forms"} label={"Forms"} />
                </Inline>
                <SettingRow label={"Pause new runs"} note={"Runs already started finish"}>
                  <SettingSwitch
                    ep={api.updateWorkflowSettings}
                    params={{ workflowId: id }}
                    field="pauseNewRuns"
                    value={d.settings?.pauseNewRuns}
                    label={"Pause new runs"}
                  />
                </SettingRow>
              </Panel>
              <Panel title={"Deadlines and identity"}>
                <Inline>
                  <Text bold>{"Overall deadline"}</Text>
                  <Text muted>{"By category, from the supply code"}</Text>
                  <ActionButton ep={api.change} params={{ workflowId: id }} label={"Change"} />
                </Inline>
                <SettingRow label={"Working days"} note={"Skip Sundays, second Saturdays and state holidays"}>
                  <SettingSwitch
                    ep={api.updateWorkflowSettings}
                    params={{ workflowId: id }}
                    field="workingDays"
                    value={d.settings?.workingDays}
                    label={"Working days"}
                  />
                </SettingRow>
                <Inline>{d.text ? <Text>{d.text}</Text> : null}</Inline>
                <SettingRow label={"Tell the owner when"} note={"A run fails, is stopped, or misses its deadline"}>
                  <SettingSwitch
                    ep={api.updateWorkflowSettings}
                    params={{ workflowId: id }}
                    field="tellOwnerWhen"
                    value={d.settings?.tellOwnerWhen}
                    label={"Tell the owner when"}
                  />
                </SettingRow>
              </Panel>
              <Panel title={"Owner"}>
                <Inline>
                  <PersonAvatar name={"Priya Sen"} />
                  <NavLink to={"/user/u1"}>{"Priya Sen"}</NavLink>
                  <Text muted>{"Commercial"}</Text>
                  <ActionButton ep={api.transfer} params={{ workflowId: id }} label={"Transfer"} />
                </Inline>
              </Panel>
              <Panel title={"Records"}>
                <SettingRow label={"Keep run history"} note={"Then archived to the records store"}>
                  <SettingSelect
                    ep={api.updateWorkflowSettings}
                    params={{ workflowId: id }}
                    field="keepRunHistory"
                    value={d.settings?.keepRunHistory}
                    label={"Keep run history"}
                    options={["3 years", "7 years"]}
                  />
                </SettingRow>
                <NavLink to={"/monitoring/audit"}>{"Audit log"}</NavLink>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
