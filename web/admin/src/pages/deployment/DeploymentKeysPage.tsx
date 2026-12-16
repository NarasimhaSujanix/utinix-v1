// Deployment › Keys & secrets (/deployment/keys).
// Data: deployment.getKeysSummary, deployment.updateKeysSettings, deployment.listKeys, deployment.rotateKey.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import type { KeysRow } from "../../api/types/deployment";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSwitch,
} from "../../components";

const colsKeys: Column<KeysRow>[] = [
  { label: "Secret", width: "30%", render: (r) => <RichCell text={r.secret} bold /> },
  { label: "Type", width: "18%", render: (r) => <RichCell text={r.type} /> },
  { label: "Used by", width: "22%", render: (r) => <RichCell text={r.used} /> },
  { label: "Last rotated", width: "14%", render: (r) => <RichCell text={r.lastRotated} /> },
  {
    label: "",
    width: "16%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.rotateKey} params={{ id: r.id }} label={"Rotate"} />
      </Inline>
    ),
  },
];

export default function DeploymentKeysPage() {
  const summary = useApiQuery(api.getKeysSummary);
  const qKeys = useApiQuery(api.listKeys);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Keys and secrets"}
              subtitle={"Encryption keys and connector credentials live in your own vault. Utinix never holds them."}
            />
            <DataTable query={qKeys} columns={colsKeys} />
            <Panel>
              <SettingRow label={"Rotate credentials automatically"} note={"Every 90 days"}>
                <SettingSwitch
                  ep={api.updateKeysSettings}
                  field="rotateCredentialsAutomatically"
                  value={d.settings.rotateCredentialsAutomatically}
                  label={"Rotate credentials automatically"}
                />
              </SettingRow>
              <SettingRow label={"Require two people to export a key"}>
                <SettingSwitch
                  ep={api.updateKeysSettings}
                  field="requireTwoPeopleExport"
                  value={d.settings.requireTwoPeopleExport}
                  label={"Require two people to export a key"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
