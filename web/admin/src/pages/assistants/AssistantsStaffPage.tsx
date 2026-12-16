// Assistants › Staff-built (/assistants/staff).
// Data: assistants.getStaffSummary, assistants.updateStaffSettings, assistants.listStaff.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import type { StaffRow } from "../../api/types/assistants";
import type { Column } from "../../components";
import {
  DataTable,
  Inline,
  Loadable,
  NavButton,
  PageHeader,
  PageTabs,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSwitch,
  StatGrid,
  Text,
} from "../../components";

const colsStaff: Column<StaffRow>[] = [
  { label: "Assistant", width: "24%", render: (r) => <RichCell text={r.assistant} bold /> },
  { label: "Built by", width: "16%", render: (r) => <RichCell text={r.built} person={r.built} /> },
  { label: "Shared with", width: "16%", render: (r) => <RichCell text={r.shared} /> },
  { label: "Knowledge", width: "16%", render: (r) => <RichCell text={r.knowledge} /> },
  { label: "Tools", width: "12%", render: (r) => <RichCell text={r.tools} /> },
  { label: "Uses", width: "6%", align: "right", render: (r) => <RichCell text={r.uses} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function AssistantsStaffPage() {
  const summary = useApiQuery(api.getStaffSummary);
  const qStaff = useApiQuery(api.listStaff);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Assistants"}
              subtitle={
                "Assistants that staff build for their own teams. Anyone allowed can build one; publishing to a group needs a moderator’s approval."
              }
            />
            <PageTabs
              tabs={[
                { label: "Library", to: "/assistants" },
                { label: "Staff-built", to: "/assistants/staff", badge: "6" },
                { label: "Owner changes", to: "/assistants/owners", badge: "3" },
              ]}
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qStaff} columns={colsStaff} />
            <Panel>
              <Inline>
                <Text bold>{"Who can build assistants"}</Text>
                <Text muted>{"Set per group in Feature permissions"}</Text>
                <NavButton to={"/access/features"} label={"Feature permissions"} />
              </Inline>
              <SettingRow
                label={"Require approval to publish"}
                note={"An assistant moderator checks knowledge, tools and a short test before others can use it"}
              >
                <SettingSwitch
                  ep={api.updateStaffSettings}
                  field="requireApprovalPublish"
                  value={d.settings.requireApprovalPublish}
                  label={"Require approval to publish"}
                />
              </SettingRow>
              <SettingRow label={"Run the shared red-team suite before publishing"}>
                <SettingSwitch
                  ep={api.updateStaffSettings}
                  field="runSharedRedTeam"
                  value={d.settings.runSharedRedTeam}
                  label={"Run the shared red-team suite before publishing"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
