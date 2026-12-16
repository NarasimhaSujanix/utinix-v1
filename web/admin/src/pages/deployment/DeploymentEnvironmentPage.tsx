// Deployment › Environment (/deployment/environment).
// Data: deployment.getEnvironmentSummary, deployment.listPlatformLayers.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import type { PlatformLayersRow } from "../../api/types/deployment";
import type { Column } from "../../components";
import {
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
  StatGrid,
  StatusChip,
} from "../../components";

const colsPlatformLayers: Column<PlatformLayersRow>[] = [
  { label: "Layer", width: "20%", render: (r) => <RichCell text={r.layer} bold /> },
  { label: "Does", width: "36%", render: (r) => <RichCell text={r.does} /> },
  { label: "Version", width: "14%", render: (r) => <RichCell text={r.version} code /> },
  { label: "Instances", width: "14%", align: "right", render: (r) => <RichCell text={r.instances} /> },
  { label: "Health", width: "16%", render: (r) => <RichCell status={r.health} /> },
];

export default function DeploymentEnvironmentPage() {
  const summary = useApiQuery(api.getEnvironmentSummary);
  const qPlatformLayers = useApiQuery(api.listPlatformLayers);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Environment"}
              subtitle={
                "Your racks, run and upgraded by your IT team. No hidden dependency on Utinix to keep it alive."
              }
              actions={
                <>
                  <StatusChip label={"Production"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Columns cols={2}>
              <Panel title={"Sites"}>
                <ItemList items={d.sitesItems} />
              </Panel>
              <Panel title={"Encryption"}>
                <KeyValues items={d.encryptionDetails} />
              </Panel>
            </Columns>
            <Heading>{"Platform layers"}</Heading>
            <DataTable query={qPlatformLayers} columns={colsPlatformLayers} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
