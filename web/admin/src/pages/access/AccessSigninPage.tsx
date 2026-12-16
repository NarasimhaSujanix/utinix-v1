// Users & access › Sign-in policies (/access/signin).
// Data: access.getSigninSummary, access.updateSigninSettings, access.listConditions, access.updateCondition, access.save2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { ConditionsRow } from "../../api/types/access";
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
  SettingInput,
  SettingRow,
  SettingSelect,
  SettingSwitch,
} from "../../components";

const colsConditions: Column<ConditionsRow>[] = [
  { label: "Who", width: "16%", render: (r) => <RichCell text={r.who} bold /> },
  { label: "Where", width: "16%", render: (r) => <RichCell text={r.where} /> },
  { label: "Rule", width: "54%", render: (r) => <RichCell text={r.rule} /> },
  {
    label: "",
    width: "14%",
    align: "right",
    render: (r) => (
      <SettingSwitch
        ep={api.updateCondition}
        params={{ id: r.id }}
        field="actions"
        value={r.actions}
        label={"Option"}
      />
    ),
  },
];

export default function AccessSigninPage() {
  const summary = useApiQuery(api.getSigninSummary);
  const qConditions = useApiQuery(api.listConditions);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Sign-in policies"}
              subtitle={
                "How local accounts and external users prove who they are, and conditions that apply to everyone. Directory users follow your directory’s own policy as well."
              }
              actions={
                <>
                  <ActionButton ep={api.save2} label={"Save"} variant="primary" />
                </>
              }
            />
            <Heading>{"Conditions"}</Heading>
            <DataTable query={qConditions} columns={colsConditions} />
            <Columns cols={2}>
              <Panel title={"Local account passwords"}>
                <SettingRow label={"Minimum length"}>
                  <SettingInput
                    ep={api.updateSigninSettings}
                    field="minimumLength"
                    value={d.settings.minimumLength}
                    label={"Minimum length"}
                  />
                </SettingRow>
                <SettingRow label={"Check against breached passwords"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="checkAgainstBreachedPasswords"
                    value={d.settings.checkAgainstBreachedPasswords}
                    label={"Check against breached passwords"}
                  />
                </SettingRow>
                <SettingRow label={"Lock after failed attempts"} note={"15 minutes"}>
                  <SettingInput
                    ep={api.updateSigninSettings}
                    field="lockAfterFailedAttempts"
                    value={d.settings.lockAfterFailedAttempts}
                    label={"Lock after failed attempts"}
                  />
                </SettingRow>
                <ItemList items={d.localAccountPasswordsItems} />
              </Panel>
              <Panel title={"Second factor methods"}>
                <SettingRow label={"Authenticator app"} note={"Staff, local accounts, vendors"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="authenticatorApp"
                    value={d.settings.authenticatorApp}
                    label={"Authenticator app"}
                  />
                </SettingRow>
                <SettingRow label={"Security key (FIDO2)"} note={"Required for admin roles"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="securityKeyFido2"
                    value={d.settings.securityKeyFido2}
                    label={"Security key (FIDO2)"}
                  />
                </SettingRow>
                <SettingRow label={"SMS one-time code + PIN"} note={"Field staff on basic phones only"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="smsOneTimeCode"
                    value={d.settings.smsOneTimeCode}
                    label={"SMS one-time code + PIN"}
                  />
                </SettingRow>
                <SettingRow label={"Email one-time code"} note={"Vendors with occasional use"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="emailOneTimeCode"
                    value={d.settings.emailOneTimeCode}
                    label={"Email one-time code"}
                  />
                </SettingRow>
              </Panel>
            </Columns>
            <Panel title={"Linking accounts"}>
              <SettingRow
                label={"Link a local account when a directory account appears"}
                note={"Matched on employee ID, then email. History and ownership move across."}
              >
                <SettingSwitch
                  ep={api.updateSigninSettings}
                  field="linkLocalAccountWhen"
                  value={d.settings.linkLocalAccountWhen}
                  label={"Link a local account when a directory account appears"}
                />
              </SettingRow>
              <SettingRow label={"Activation links last"}>
                <SettingSelect
                  ep={api.updateSigninSettings}
                  field="activationLinksLast"
                  value={d.settings.activationLinksLast}
                  label={"Activation links last"}
                  options={["72 hours", "24 hours", "7 days"]}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
