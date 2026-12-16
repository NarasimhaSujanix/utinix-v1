// Integrations › Channels (/integrations/channels).
// Data: integrations.getChannelsSummary, integrations.updateChannelsSettings, integrations.listChannels.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/integrations";
import { useApiQuery } from "../../api/hooks";
import type { ChannelsRow } from "../../api/types/integrations";
import type { Column } from "../../components";
import { DataTable, Loadable, PageHeader, Panel, RichCell, Section, SettingRow, SettingSwitch } from "../../components";

const colsChannels: Column<ChannelsRow>[] = [
  { label: "Channel", width: "22%", render: (r) => <RichCell text={r.channel} bold /> },
  { label: "How", width: "28%", render: (r) => <RichCell text={r.how} /> },
  { label: "Assistants", width: "28%", render: (r) => <RichCell text={r.assistants} /> },
  { label: "Users", width: "10%", align: "right", render: (r) => <RichCell text={r.users} /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
];

export default function IntegrationsChannelsPage() {
  const summary = useApiQuery(api.getChannelsSummary);
  const qChannels = useApiQuery(api.listChannels);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Channels"}
              subtitle={"Where staff can reach the assistants – not only the Utinix workspace."}
            />
            <DataTable query={qChannels} columns={colsChannels} />
            <Panel>
              <SettingRow
                label={"Low-bandwidth mode for field offices"}
                note={"Text first, images on tap, shorter answers"}
              >
                <SettingSwitch
                  ep={api.updateChannelsSettings}
                  field="lowBandwidthModeField"
                  value={d.settings.lowBandwidthModeField}
                  label={"Low-bandwidth mode for field offices"}
                />
              </SettingRow>
              <SettingRow label={"Same guardrails and audit on every channel"} note={"Cannot be turned off"}>
                <SettingSwitch
                  ep={api.updateChannelsSettings}
                  field="sameGuardrailsAuditEvery"
                  value={d.settings.sameGuardrailsAuditEvery}
                  label={"Same guardrails and audit on every channel"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
