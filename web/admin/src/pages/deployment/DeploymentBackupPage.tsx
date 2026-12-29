// Deployment › Backup and disaster recovery (/deployment/backup): tested restores and a warm standby.
// View only: the infrastructure team runs restores and failover drills. Data: deployment.getBackups.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import { Callout, DeploymentViewOnly, Loadable, PageHeader, RowTable, Section, StatGrid, StatusChip } from "../../components";

export default function DeploymentBackupPage() {
  const q = useApiQuery(api.getBackups);
  return (
    <Section>
      <PageHeader title="Backup and disaster recovery" subtitle="Tested restores and a warm standby site." />
      <Loadable query={q}>
        {(d) => (
          <>
            <DeploymentViewOnly />
            {d.drill ? <Callout>{d.drill}</Callout> : null}
            <StatGrid stats={d.stats} />
            <RowTable
              rows={d.items}
              columns={[
                { label: "Backup", width: "30%", render: (b) => <b style={{ fontSize: 13 }}>{b.backup}</b> },
                { label: "Started", width: "20%", render: (b) => b.started },
                { label: "Size", width: "15%", align: "right", render: (b) => b.size },
                { label: "Where", width: "20%", render: (b) => b.where },
                { label: "Result", width: "15%", render: (b) => <StatusChip label={b.result} /> },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
