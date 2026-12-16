// Collection › syncs (/collection/:id/syncs).
// Data: knowledge.getCollectionSyncs, knowledge.listCollectionSyncs, knowledge.syncNow5, knowledge.addDocuments5.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { CollectionSyncsRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import { ActionButton, Crumbs, DataTable, Loadable, PageHeader, PageTabs, RichCell, Section } from "../../components";

const colsSyncs: Column<CollectionSyncsRow>[] = [
  { label: "When", width: "16%", render: (r) => <RichCell text={r.when} /> },
  { label: "Source", width: "22%", render: (r) => <RichCell text={r.source} /> },
  { label: "Added", width: "12%", align: "right", render: (r) => <RichCell text={r.added} /> },
  { label: "Changed", width: "12%", align: "right", render: (r) => <RichCell text={r.changed} /> },
  { label: "Removed", width: "12%", align: "right", render: (r) => <RichCell text={r.removed} /> },
  { label: "Failed", width: "12%", align: "right", render: (r) => <RichCell text={r.failed} trend={r.failedTrend} /> },
  { label: "Took", width: "14%", render: (r) => <RichCell text={r.took} /> },
];

export default function CollectionSyncsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getCollectionSyncs, { collectionId: id });
  const qSyncs = useApiQuery(api.listCollectionSyncs, { collectionId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Knowledge", to: "/knowledge/collections" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton ep={api.syncNow5} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments5}
                    params={{ collectionId: id }}
                    label={"Add documents"}
                    variant="primary"
                  />
                </>
              }
            />
            <PageTabs
              tabs={[
                { label: "Overview", to: `/collection/${id}/overview` },
                { label: "Documents", to: `/collection/${id}/documents`, badge: "6" },
                { label: "Sources", to: `/collection/${id}/sources`, badge: "1" },
                { label: "Reading quality", to: `/collection/${id}/quality`, badge: "3" },
                { label: "Sync history", to: `/collection/${id}/syncs` },
                { label: "Access", to: `/collection/${id}/access` },
                { label: "Settings", to: `/collection/${id}/settings` },
              ]}
            />
            <DataTable query={qSyncs} columns={colsSyncs} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
