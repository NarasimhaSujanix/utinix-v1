// Knowledge › Collections (/knowledge/collections).
// Data: knowledge.getCollectionsSummary, knowledge.listCollections, knowledge.createCollection.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { CollectionsRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsCollections: Column<CollectionsRow>[] = [
  {
    label: "Collection",
    width: "24%",
    render: (r) => <RichCell text={r.collection} status={r.collectionStatus} to={r.to} bold />,
  },
  { label: "Department", width: "11%", render: (r) => <RichCell text={r.department} /> },
  { label: "Owner", width: "14%", render: (r) => <RichCell text={r.owner} person={r.owner} /> },
  { label: "Docs", width: "7%", align: "right", render: (r) => <RichCell text={r.docs} /> },
  { label: "Source", width: "20%", render: (r) => <RichCell text={r.source} /> },
  { label: "Refresh", width: "12%", render: (r) => <RichCell text={r.refresh} /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
];

export default function KnowledgeCollectionsPage() {
  const summary = useApiQuery(api.getCollectionsSummary);
  const qCollections = useApiQuery(api.listCollections);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Collections"}
              subtitle={
                "Your organisation’s memory, one collection per department. Each has an owner, one or more sources and a refresh schedule."
              }
              actions={
                <>
                  <ActionButton ep={api.createCollection} label={"New collection"} variant="primary" />
                </>
              }
            />
            <Columns cols={4}>
              <Panel>
                <Text bold>{"1 · Connect or upload"}</Text>
                <Text muted>{"SharePoint, Google Drive, file shares, e-Office, web pages – or upload files."}</Text>
              </Panel>
              <Panel>
                <Text bold>{"2 · Read"}</Text>
                <Text muted>{"Lens reads text, scans and tables, and labels each section."}</Text>
              </Panel>
              <Panel>
                <Text bold>{"3 · Check"}</Text>
                <Text muted>{"Malware scan, personal data, duplicates and versions."}</Text>
              </Panel>
              <Panel>
                <Text bold>{"4 · Index with permissions"}</Text>
                <Text muted>{"Searchable only by people allowed to open the original."}</Text>
              </Panel>
            </Columns>
            <StatGrid stats={d.stats} />
            <DataTable query={qCollections} columns={colsCollections} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
