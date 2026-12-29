// Deployment › Keys and secrets (/deployment/keys): encryption keys and connector credentials in your
// own vault. View only: rotation runs by vault policy. Data: deployment.listSecrets.
import Box from "@mui/material/Box";
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import { DeploymentViewOnly, Loadable, PageHeader, Panel, RowTable, Section, SettingRow, StatusChip, Text } from "../../components";

export default function DeploymentKeysPage() {
  const q = useApiQuery(api.listSecrets);
  return (
    <Section>
      <PageHeader title="Keys and secrets" subtitle="Encryption keys and connector credentials live in your own vault. Utinix never holds them." />
      <Loadable query={q}>
        {(d) => (
          <>
            <DeploymentViewOnly />
            <RowTable
              rows={d.items}
              columns={[
                { label: "Secret", width: "30%", render: (s) => <b style={{ fontSize: 13 }}>{s.name}</b> },
                { label: "Type", width: "18%", render: (s) => s.type },
                { label: "Used by", width: "22%", render: (s) => s.usedBy },
                { label: "Last rotated", width: "16%", render: (s) => <Box component="span" sx={{ fontSize: 13, color: s.expired ? "error.main" : "text.primary" }}>{s.lastRotated}</Box> },
                { label: "Next rotation", width: "14%", render: (s) => s.expired ? <StatusChip label="Overdue" tone="err" /> : <Text>By vault policy</Text> },
              ]}
            />
            <Panel outlined>
              <SettingRow label="Credential rotation" note={d.autoRotate ? "Automatic every 90 days, set in your vault" : "Manual, set in your vault"}><StatusChip label={d.autoRotate ? "On" : "Off"} tone={d.autoRotate ? "ok" : "mut"} /></SettingRow>
              <SettingRow label="Two people needed to export a key" note="Enforced by your vault"><StatusChip label="On" tone="ok" /></SettingRow>
            </Panel>
            <Text muted>Values are never shown here; only the vault can read them.</Text>
          </>
        )}
      </Loadable>
    </Section>
  );
}
