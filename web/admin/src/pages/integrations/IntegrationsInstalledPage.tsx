// Integrations › Installed (/integrations/installed).
// Data: integrations.getInstalledSummary, integrations.listInstalled.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/integrations";
import { useApiQuery } from "../../api/hooks";
import type { InstalledRow } from "../../api/types/integrations";
import type { Column } from "../../components";
import { DataTable, Loadable, NavButton, PageHeader, RichCell, Section, StatGrid } from "../../components";

const colsInstalled: Column<InstalledRow>[] = [
  { label: "Connector", width: "24%", render: (r) => <RichCell text={r.connector} status={r.connectorStatus} bold /> },
  { label: "Category", width: "18%", render: (r) => <RichCell note={r.category} /> },
  { label: "Kinds", width: "16%", render: (r) => <RichCell tags={r.kinds} /> },
  { label: "Sync", width: "10%", render: (r) => <RichCell text={r.sync} /> },
  { label: "Runs as", width: "16%", render: (r) => <RichCell text={r.runs} /> },
  { label: "Writes", width: "8%", render: (r) => <RichCell note={r.writesNote} status={r.writes} /> },
  { label: "Health", width: "8%", render: (r) => <RichCell status={r.health} /> },
];

export default function IntegrationsInstalledPage() {
  const summary = useApiQuery(api.getInstalledSummary);
  const qInstalled = useApiQuery(api.listInstalled);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Installed connectors"}
              subtitle={
                "Each runs inside your network, carries each person’s own permissions, reads before it writes, and waits for approval on every change."
              }
              actions={
                <>
                  <NavButton to={"/integrations/catalog"} label={"Add connector"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qInstalled} columns={colsInstalled} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
