// Deployment › Backup & DR (/deployment/backup).
// Data: deployment.getBackupSummary, deployment.listBackup, deployment.runFailoverDrill.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import type { BackupRow } from "../../api/types/deployment";
import type { Column } from "../../components";
import { ActionButton, DataTable, Loadable, PageHeader, RichCell, Section, StatGrid } from "../../components";

const colsBackup: Column<BackupRow>[] = [
  { label: "Backup", width: "30%", render: (r) => <RichCell text={r.backup} bold /> },
  { label: "Started", width: "20%", render: (r) => <RichCell text={r.started} /> },
  { label: "Size", width: "15%", align: "right", render: (r) => <RichCell text={r.size} /> },
  { label: "Where", width: "20%", render: (r) => <RichCell text={r.where} /> },
  { label: "Result", width: "15%", render: (r) => <RichCell status={r.result} /> },
];

export default function DeploymentBackupPage() {
  const summary = useApiQuery(api.getBackupSummary);
  const qBackup = useApiQuery(api.listBackup);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Backup and disaster recovery"}
              subtitle={"Tested restores and a warm standby site."}
              actions={
                <>
                  <ActionButton ep={api.runFailoverDrill} label={"Run failover drill"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qBackup} columns={colsBackup} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
