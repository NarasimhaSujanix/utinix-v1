// Settings › Organisation (/settings/org).
// Data: settings.getOrgSummary, settings.updateOrgSettings, settings.save.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/settings";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Field,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingSelect,
  Text,
} from "../../components";

export default function SettingsOrgPage() {
  const summary = useApiQuery(api.getOrgSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader title={"Organisation"} />
            <Panel>
              <Columns cols={2}>
                <Field label={"Organisation name"}>
                  <SettingInput
                    ep={api.updateOrgSettings}
                    field="organisationName"
                    value={d.settings.organisationName}
                    label={"Organisation name"}
                  />
                </Field>
                <Field label={"Workspace address"}>
                  <SettingInput
                    ep={api.updateOrgSettings}
                    field="workspaceAddress"
                    value={d.settings.workspaceAddress}
                    label={"Workspace address"}
                  />
                </Field>
                <Field label={"Default language"}>
                  <SettingSelect
                    ep={api.updateOrgSettings}
                    field="defaultLanguage"
                    value={d.settings.defaultLanguage}
                    label={"Default language"}
                    options={["English (India)", "हिन्दी", "বাংলা"]}
                  />
                </Field>
                <Field label={"Time zone"}>
                  <SettingSelect
                    ep={api.updateOrgSettings}
                    field="timeZone"
                    value={d.settings.timeZone}
                    label={"Time zone"}
                    options={["India (IST, UTC+05:30)"]}
                  />
                </Field>
              </Columns>
              <Text muted>{"Organisation logo"}</Text>
              <ActionButton ep={api.save} label={"Save"} variant="primary" />
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
