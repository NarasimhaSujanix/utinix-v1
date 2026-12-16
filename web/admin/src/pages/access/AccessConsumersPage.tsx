// Users & access › Consumer channels (/access/consumers).
// Data: access.getConsumersSummary, access.updateConsumersSettings, access.activity2, access.settings.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Callout,
  Columns,
  Heading,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  SettingSwitch,
  StatGrid,
  Text,
} from "../../components";

export default function AccessConsumersPage() {
  const summary = useApiQuery(api.getConsumersSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Consumer channels"}
              subtitle={
                "Consumers never get accounts in Utinix. They talk to one public assistant through your website, WhatsApp, the consumer app or the phone line, and can only see their own account after a one-time code."
              }
              actions={
                <>
                  <ActionButton ep={api.activity2} label={"Activity"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.items} />
                <Text bold>{"Website chat"}</Text>
                <Text muted>{"41,200 conversations · Consumer Help Assistant"}</Text>
                <Inline>
                  <ActionButton ep={api.settings} label={"Settings"} />
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="websiteChat"
                    value={d.settings.websiteChat}
                    label={"Website chat on"}
                  />
                </Inline>
              </Panel>
              <Panel>
                <ItemList items={d.items2} />
                <Text bold>{"WhatsApp"}</Text>
                <Text muted>{"96,800 conversations · Consumer Help Assistant"}</Text>
                <Inline>
                  <ActionButton ep={api.settings} label={"Settings"} />
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="whatsapp"
                    value={d.settings.whatsapp}
                    label={"WhatsApp on"}
                  />
                </Inline>
              </Panel>
              <Panel>
                <ItemList items={d.items3} />
                <Text bold>{"Consumer mobile app"}</Text>
                <Text muted>{"8,450 conversations · Consumer Help Assistant"}</Text>
                <Inline>
                  <ActionButton ep={api.settings} label={"Settings"} />
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="consumerMobileApp"
                    value={d.settings.consumerMobileApp}
                    label={"Consumer mobile app on"}
                  />
                </Inline>
              </Panel>
              <Panel>
                <ItemList items={d.items4} />
                <Text bold>{"Phone (voice, IVR)"}</Text>
                <Text muted>{"— conversations · Consumer Help Assistant"}</Text>
                <Inline>
                  <ActionButton ep={api.settings} label={"Settings"} />
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="phoneVoiceIvr"
                    value={d.settings.phoneVoiceIvr}
                    label={"Phone (voice, IVR) on"}
                  />
                </Inline>
              </Panel>
            </Columns>
            <Heading>{"What consumers can do"}</Heading>
            <Columns cols={3}>
              <Panel>
                <Text bold>{"Without verifying"}</Text>
                <ItemList items={d.consumersCanDoItems} />
              </Panel>
              <Panel>
                <Text bold>{"After a one-time code to the registered mobile"}</Text>
                <ItemList items={d.consumersCanDoItems2} />
              </Panel>
              <Panel>
                <Text bold>{"Never"}</Text>
                <ItemList items={d.consumersCanDoItems3} />
              </Panel>
            </Columns>
            <Columns cols={2}>
              <Panel title={"Verifying who they are"}>
                <ItemList items={d.verifyingTheyItems} />
                <SettingRow
                  label={"If the mobile isn’t registered"}
                  note={"Consumer number + last bill amount, read-only answers"}
                >
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="ifMobileIsnT"
                    value={d.settings.ifMobileIsnT}
                    label={"If the mobile isn’t registered"}
                  />
                </SettingRow>
                <SettingRow label={"Verified session lasts"}>
                  <SettingSelect
                    ep={api.updateConsumersSettings}
                    field="verifiedSessionLasts"
                    value={d.settings.verifiedSessionLasts}
                    label={"Verified session lasts"}
                    options={["15 minutes", "30 minutes"]}
                  />
                </SettingRow>
                <SettingRow label={"Wrong codes before a 1-hour block"}>
                  <SettingInput
                    ep={api.updateConsumersSettings}
                    field="wrongCodesBefore1"
                    value={d.settings.wrongCodesBefore1}
                    label={"Wrong codes before a 1-hour block"}
                  />
                </SettingRow>
              </Panel>
              <Panel title={"Limits and handover"}>
                <Inline>
                  <Text bold>{"Answers from"}</Text>
                  <Text muted>{"Public consumer collection only"}</Text>
                  <NavButton to={"/knowledge/collections"} label={"Collection"} />
                </Inline>
                <SettingRow label={"Messages per number"} note={"Per day"}>
                  <SettingInput
                    ep={api.updateConsumersSettings}
                    field="messagesPerNumber"
                    value={d.settings.messagesPerNumber}
                    label={"Messages per number"}
                  />
                </SettingRow>
                <SettingRow label={"Hand over to a person"} note={"Call-centre agents, 8:00–20:00; otherwise a ticket"}>
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="handOverPerson"
                    value={d.settings.handOverPerson}
                    label={"Hand over to a person"}
                  />
                </SettingRow>
                <ItemList items={d.limitsHandoverItems} />
                <Inline>
                  <Text bold>{"Keep conversations"}</Text>
                  <Text muted>{"Personal data masked in the log"}</Text>
                  <Text>{"30 days"}</Text>
                </Inline>
              </Panel>
            </Columns>
            <Callout>
              <Text>
                {
                  "The consumer assistant runs with stricter guardrails than staff assistants: no opinions or promises, abuse and threat detection, hidden-instruction checks on every message, and a fixed reply when it is unsure. It cannot use agents or any staff tool."
                }
              </Text>
            </Callout>
          </>
        )}
      </Loadable>
    </Section>
  );
}
