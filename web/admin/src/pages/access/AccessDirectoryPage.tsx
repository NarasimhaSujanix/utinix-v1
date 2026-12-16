// Users & access › Directory & SSO (/access/directory).
// Data: access.getDirectorySummary, access.updateDirectorySettings, access.listAttributeMapping, access.testSign.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { AttributeMappingRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Heading,
  ItemList,
  KeyValues,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSelect,
  SettingSwitch,
} from "../../components";

const colsAttributeMapping: Column<AttributeMappingRow>[] = [
  { label: "Utinix field", width: "30%", render: (r) => <RichCell text={r.utinixField} /> },
  { label: "Directory attribute", width: "40%", render: (r) => <RichCell text={r.directoryAttribute} /> },
  { label: "Used for", width: "30%", render: (r) => <RichCell text={r.used} /> },
];

export default function AccessDirectoryPage() {
  const summary = useApiQuery(api.getDirectorySummary);
  const qAttributeMapping = useApiQuery(api.listAttributeMapping);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Directory & SSO"}
              subtitle={"Staff sign in with their existing office account and a second factor."}
              actions={
                <>
                  <ActionButton ep={api.testSign} label={"Test sign-in"} />
                </>
              }
            />
            <Columns cols={2}>
              <Panel>
                <ItemList items={d.items} />
                <KeyValues items={d.detailsDetails} />
              </Panel>
              <Panel>
                <ItemList items={d.items2} />
                <KeyValues items={d.detailsDetails2} />
              </Panel>
            </Columns>
            <Heading>{"Attribute mapping"}</Heading>
            <DataTable query={qAttributeMapping} columns={colsAttributeMapping} />
            <Panel>
              <SettingRow label={"Session length"} note={"Sign out after inactivity"}>
                <SettingSelect
                  ep={api.updateDirectorySettings}
                  field="sessionLength"
                  value={d.settings.sessionLength}
                  label={"Session length"}
                  options={["30 minutes", "8 hours", "12 hours"]}
                />
              </SettingRow>
              <SettingRow
                label={"Remove access for leavers immediately"}
                note={"When a user is disabled in the directory"}
              >
                <SettingSwitch
                  ep={api.updateDirectorySettings}
                  field="removeAccessLeaversImmediately"
                  value={d.settings.removeAccessLeaversImmediately}
                  label={"Remove access for leavers immediately"}
                />
              </SettingRow>
              <SettingRow label={"Allow mobile app sign-in"} note={"With device check and second factor"}>
                <SettingSwitch
                  ep={api.updateDirectorySettings}
                  field="allowMobileAppSign"
                  value={d.settings.allowMobileAppSign}
                  label={"Allow mobile app sign-in"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
