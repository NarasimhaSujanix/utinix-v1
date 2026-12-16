// User › overview (/user/:id).
// Data: access.getUserOverview, access.updateUserSettings, access.signOutEverywhere, access.suspend.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Crumbs,
  Inline,
  ItemList,
  KeyValues,
  Lines,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  SettingSelect,
  Split,
  Text,
} from "../../components";

export default function UserOverviewPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getUserOverview, { userId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/users" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton ep={api.signOutEverywhere} params={{ userId: id }} label={"Sign out everywhere"} />
                  <ActionButton ep={api.suspend} params={{ userId: id }} label={"Suspend"} variant="danger" />
                </>
              }
            />
            <ItemList items={d.items} />
            <PageTabs
              tabs={[
                { label: "Overview", to: `/user/${id}/overview` },
                { label: "Effective access", to: `/user/${id}/access` },
                { label: "Sign-in & devices", to: `/user/${id}/signin` },
                { label: "Activity", to: `/user/${id}/activity` },
                { label: "History", to: `/user/${id}/history` },
              ]}
            />
            <Split>
              <Section dense>
                <Panel title={"Profile"}>
                  <KeyValues items={d.profileDetails} />
                  <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
                </Panel>
                <Columns cols={3}>
                  <Panel>
                    <Text muted>{"Questions (30 days)"}</Text>
                    <Text bold>{d.questions30Days}</Text>
                  </Panel>
                  <Panel>
                    <Text muted>{"Blocked by guardrails"}</Text>
                    <Text bold>{d.blockedGuardrails}</Text>
                  </Panel>
                  <Panel>
                    <Text muted>{"Approvals given"}</Text>
                    <Text bold>{d.approvalsGiven}</Text>
                  </Panel>
                </Columns>
              </Section>
              <Section dense>
                <Panel title={"Role"}>
                  <SettingSelect
                    ep={api.updateUserSettings}
                    params={{ userId: id }}
                    field="adminRole"
                    value={d.settings?.adminRole}
                    label={"Admin role"}
                    options={[
                      "Platform admin",
                      "Security admin",
                      "Assistant owner",
                      "Knowledge owner",
                      "Budget owner",
                      "Auditor",
                      "Member",
                    ]}
                  />
                </Panel>
                <Panel title={"Owns"}>
                  <Lines items={d.owns} />
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
