// Users & access › Document permissions (/access/documents).
// Data: access.getDocumentsSummary, access.listDocuments, access.syncPermissions.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { DocumentsRow } from "../../api/types/access";
import type { Column } from "../../components";
import { ActionButton, DataTable, Loadable, PageHeader, RichCell, Section, StatGrid } from "../../components";

const colsDocuments: Column<DocumentsRow>[] = [
  { label: "Collection", width: "28%", render: (r) => <RichCell text={r.collection} bold /> },
  { label: "Rules come from", width: "24%", render: (r) => <RichCell text={r.rulesCome} /> },
  { label: "Restricted docs", width: "14%", align: "right", render: (r) => <RichCell text={r.restrictedDocs} /> },
  { label: "Template", width: "16%", render: (r) => <RichCell text={r.template} /> },
  { label: "Last sync", width: "18%", render: (r) => <RichCell text={r.lastSync} /> },
];

export default function AccessDocumentsPage() {
  const summary = useApiQuery(api.getDocumentsSummary);
  const qDocuments = useApiQuery(api.listDocuments);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Document permissions"}
              subtitle={"Access rules are synced from each source, and applied inside the search itself."}
              actions={
                <>
                  <ActionButton ep={api.syncPermissions} label={"Sync permissions"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qDocuments} columns={colsDocuments} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
