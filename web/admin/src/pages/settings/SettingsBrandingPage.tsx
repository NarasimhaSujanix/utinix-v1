// Settings › Branding & banners (/settings/branding).
// Data: settings.getBrandingSummary, settings.updateBrandingSettings, settings.listBanners, settings.saveBranding, settings.createBanner.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/settings";
import { useApiQuery } from "../../api/hooks";
import type { BannersRow } from "../../api/types/settings";
import type { Column } from "../../components";
import {
  ActionButton,
  Callout,
  Columns,
  DataTable,
  Field,
  Heading,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingInput,
  Split,
  Text,
} from "../../components";

const colsBanners: Column<BannersRow>[] = [
  { label: "Type", width: "14%", render: (r) => <RichCell text={r.type} bold /> },
  { label: "Message", width: "44%", render: (r) => <RichCell text={r.message} /> },
  { label: "Audience", width: "14%", render: (r) => <RichCell text={r.audience} /> },
  { label: "When", width: "16%", render: (r) => <RichCell text={r.when} /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
];

export default function SettingsBrandingPage() {
  const summary = useApiQuery(api.getBrandingSummary);
  const qBanners = useApiQuery(api.listBanners);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Branding and banners"}
              subtitle={"Your name, logo and colours on the workspace, and messages to every user."}
            />
            <Split>
              <Section dense>
                <Panel>
                  <Columns cols={2}>
                    <Field label={"Workspace name"} hint={"Shown to staff, e.g. your utility’s own assistant name."}>
                      <SettingInput
                        ep={api.updateBrandingSettings}
                        field="workspaceName"
                        value={d.settings.workspaceName}
                        label={"Workspace name"}
                      />
                    </Field>
                    <Field label={"Sign-in page message"}>
                      <SettingInput
                        ep={api.updateBrandingSettings}
                        field="signPageMessage"
                        value={d.settings.signPageMessage}
                        label={"Sign-in page message"}
                      />
                    </Field>
                  </Columns>
                  <Field label={""}>
                    <Text>{"Accent colour"}</Text>
                  </Field>
                  <Text muted>{"Organisation logo"}</Text>
                  <Field label={"Disclaimer under every answer"}>
                    <SettingInput
                      ep={api.updateBrandingSettings}
                      field="disclaimerUnderEveryAnswer"
                      value={d.settings.disclaimerUnderEveryAnswer}
                      label={"Disclaimer under every answer"}
                    />
                  </Field>
                  <ActionButton ep={api.saveBranding} label={"Save branding"} variant="primary" />
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Preview"}>
                  <Panel title={"Utinix AI"}>
                    <Callout>
                      <Text>{"Utinix AI will be unavailable Sat 13 Dec, 10 pm – 12 am for an upgrade."}</Text>
                    </Callout>
                  </Panel>
                </Panel>
              </Section>
            </Split>
            <Heading
              aside={
                <>
                  <ActionButton ep={api.createBanner} label={"New banner"} variant="primary" />
                </>
              }
            >
              {"Banners"}
            </Heading>
            <DataTable query={qBanners} columns={colsBanners} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
