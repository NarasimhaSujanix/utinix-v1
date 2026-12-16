// Collection › documents (/collection/:id/documents).
// Data: knowledge.getCollectionDocuments, knowledge.updateCollectionSettings, knowledge.listCollectionDocuments, knowledge.syncNow2, knowledge.addDocuments2, knowledge.uploadFiles2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { CollectionDocumentsRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  Loadable,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
  SettingInput,
  SettingRow,
} from "../../components";

const colsDocuments: Column<CollectionDocumentsRow>[] = [
  {
    label: "Document",
    width: "27%",
    render: (r) => <RichCell text={r.document} note={r.documentNote} status={r.documentStatus} bold />,
  },
  { label: "Where it came from", width: "21%", render: (r) => <RichCell note={r.whereCame} /> },
  { label: "Version", width: "8%", render: (r) => <RichCell text={r.version} /> },
  { label: "Effective", width: "10%", render: (r) => <RichCell text={r.effective} /> },
  { label: "Pages", width: "6%", align: "right", render: (r) => <RichCell text={r.pages} /> },
  { label: "Read quality", width: "11%", render: (r) => <RichCell note={r.readQuality} pct={r.readQualityPct} /> },
  { label: "Status", width: "11%", render: (r) => <RichCell status={r.status} /> },
  { label: "", width: "6%", align: "right", render: () => null },
];

export default function CollectionDocumentsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getCollectionDocuments, { collectionId: id });
  const qDocuments = useApiQuery(api.listCollectionDocuments, { collectionId: id });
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
                  <ActionButton ep={api.syncNow2} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments2}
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
                { label: "Documents", to: `/collection/${id}/documents`, badge: "8" },
                { label: "Sources", to: `/collection/${id}/sources`, badge: "1" },
                { label: "Reading quality", to: `/collection/${id}/quality`, badge: "3" },
                { label: "Sync history", to: `/collection/${id}/syncs` },
                { label: "Access", to: `/collection/${id}/access` },
                { label: "Settings", to: `/collection/${id}/settings` },
              ]}
            />
            <SettingRow label={"All Indexed Needs review Held Failed Superseded"}>
              <SettingInput
                ep={api.updateCollectionSettings}
                params={{ collectionId: id }}
                field="indexedNeedsReviewHeld"
                value={d.settings?.indexedNeedsReviewHeld}
                label={"All Indexed Needs review Held Failed Superseded"}
                placeholder={"Search documents"}
              />
              <ActionButton
                ep={api.uploadFiles2}
                params={{ collectionId: id }}
                label={"Upload files"}
                variant="primary"
              />
            </SettingRow>
            <DataTable query={qDocuments} columns={colsDocuments} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
