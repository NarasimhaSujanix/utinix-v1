// Deployment › Environment (/deployment/environment): your racks, sites, encryption and the health
// of each platform layer. Data: deployment.getEnvironment.
import Box from "@mui/material/Box";
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import { Columns, DeploymentViewOnly, Heading, Icon, KeyValues, Loadable, PageHeader, Panel, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";

export default function DeploymentEnvironmentPage() {
  const q = useApiQuery(api.getEnvironment);
  return (
    <Section>
      <PageHeader title="Environment" subtitle="Your racks, run and upgraded by your IT team. No hidden dependency on Utinix to keep it alive." actions={<StatusChip label="Production" tone="sec" />} />
      <Loadable query={q}>
        {(d) => (
          <>
            <DeploymentViewOnly />
            <StatGrid stats={d.stats} />
            <Columns cols={2}>
              <Panel title="Sites" outlined>
                {d.sites.map((s) => (
                  <Box key={s.name} sx={{ display: "flex", gap: 1.5, alignItems: "center" }}><Icon name="server" /><Box sx={{ flex: 1 }}><b style={{ fontSize: 13 }}>{s.name}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{s.note}</Box></Box><StatusChip label={s.health} /></Box>
                ))}
              </Panel>
              <Panel title="Encryption" outlined><KeyValues items={d.encryption} /></Panel>
            </Columns>
            <Heading>Platform layers</Heading>
            <RowTable
              rows={d.layers}
              columns={[
                { label: "Layer", width: "20%", render: (l) => <b style={{ fontSize: 13 }}>{l.layer}</b> },
                { label: "Does", width: "36%", render: (l) => <Text>{l.does}</Text> },
                { label: "Version", width: "14%", render: (l) => <code style={{ fontSize: 13 }}>{l.version}</code> },
                { label: "Instances", width: "14%", align: "right", render: (l) => l.instances },
                { label: "Health", width: "16%", render: (l) => <StatusChip label={l.health} /> },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
