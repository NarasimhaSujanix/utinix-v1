// Deployment › Updates (/deployment/updates): signed bundles, applied in staging first and promoted
// after Proof passes. View only: the infrastructure team uploads and promotes bundles on the servers.
// Data: deployment.listUpdates.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import { DeploymentViewOnly, Loadable, PageHeader, RowTable, Section, StatusChip, Text } from "../../components";

export default function DeploymentUpdatesPage() {
  const q = useApiQuery(api.listUpdates);
  return (
    <Section>
      <PageHeader title="Updates" subtitle="Signed update bundles, applied in staging first and promoted after Proof passes." />
      <DeploymentViewOnly />
      <Loadable query={q}>
        {(d) => (
          <RowTable
            rows={d.items}
            columns={[
              { label: "Bundle", width: "12%", render: (u) => <code style={{ fontSize: 13 }}>{u.bundle}</code> },
              { label: "Released", width: "10%", render: (u) => u.released },
              { label: "Signature", width: "12%", render: (u) => <StatusChip label={u.signature} /> },
              { label: "Contents", width: "46%", render: (u) => <Text>{u.contents}</Text> },
              { label: "Status", width: "20%", render: (u) => <StatusChip label={u.status} /> },
            ]}
          />
        )}
      </Loadable>
    </Section>
  );
}
