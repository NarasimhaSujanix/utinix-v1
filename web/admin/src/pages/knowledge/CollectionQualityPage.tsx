// Collection › quality (/collection/:id/quality).
// Data: knowledge.getCollectionQuality, knowledge.listCollectionPagesThatNeed, knowledge.listCollectionKindDocument, knowledge.syncNow4, knowledge.addDocuments4, knowledge.acceptPagesThatNeedAttention, knowledge.askReScanPagesThatNeedAttention, knowledge.reReadTablePagesThatNeedAttention, knowledge.reReadPagesThatNeedAttention.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { CollectionKindDocumentRow, CollectionPagesThatNeedAttentionRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  Heading,
  Inline,
  ItemList,
  Loadable,
  NavLink,
  PageHeader,
  PageTabs,
  Panel,
  RichCell,
  Section,
  Split,
  StatGrid,
  Text,
} from "../../components";

export default function CollectionQualityPage() {
  const { id = "" } = useParams();
  const colsPagesThatNeedAttention: Column<CollectionPagesThatNeedAttentionRow>[] = [
    { label: "Document", width: "32%", render: (r) => <RichCell text={r.document} bold /> },
    { label: "Pages", width: "14%", render: (r) => <RichCell text={r.pages} /> },
    { label: "Problem", width: "24%", render: (r) => <RichCell text={r.problem} /> },
    {
      label: "",
      width: "30%",
      align: "right",
      render: (r) => (
        <Inline>
          <ActionButton
            ep={api.acceptPagesThatNeedAttention}
            params={{ collectionId: id, id: r.id }}
            label={"Accept as is"}
          />
          <ActionButton
            ep={api.askReScanPagesThatNeedAttention}
            params={{ collectionId: id, id: r.id }}
            label={"Ask for a re-scan"}
            variant="primary"
          />
          <ActionButton
            ep={api.reReadTablePagesThatNeedAttention}
            params={{ collectionId: id, id: r.id }}
            label={"Re-read as table"}
            variant="primary"
          />
          <ActionButton
            ep={api.reReadPagesThatNeedAttention}
            params={{ collectionId: id, id: r.id }}
            label={"Re-read"}
          />
        </Inline>
      ),
    },
  ];
  const colsKindDocument: Column<CollectionKindDocumentRow>[] = [
    { label: "Kind", width: "34%", render: (r) => <RichCell text={r.kind} /> },
    { label: "Documents", width: "16%", align: "right", render: (r) => <RichCell text={r.documents} /> },
    { label: "Read cleanly", width: "25%", render: (r) => <RichCell note={r.readCleanly} pct={r.readCleanlyPct} /> },
    {
      label: "Tables recovered",
      width: "25%",
      render: (r) => <RichCell note={r.tablesRecovered} pct={r.tablesRecoveredPct} />,
    },
  ];
  const summary = useApiQuery(api.getCollectionQuality, { collectionId: id });
  const qPagesThatNeedAttention = useApiQuery(api.listCollectionPagesThatNeed, { collectionId: id });
  const qKindDocument = useApiQuery(api.listCollectionKindDocument, { collectionId: id });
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
                  <ActionButton ep={api.syncNow4} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments4}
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
            <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
            <StatGrid stats={d.stats} />
            <Split>
              <Section dense>
                <Heading>{"Pages that need attention"}</Heading>
                <DataTable query={qPagesThatNeedAttention} columns={colsPagesThatNeedAttention} />
                <Heading>{"By kind of document"}</Heading>
                <DataTable query={qKindDocument} columns={colsKindDocument} />
              </Section>
              <Section dense>
                <Panel title={"Scripts found"}>
                  <ItemList items={d.scriptsFoundItems} />
                </Panel>
                <Panel title={"Labels on every passage"}>
                  <ItemList items={d.labelsEveryPassageItems} />
                </Panel>
                <Panel title={"Reading profile"}>
                  <Inline>{d.text2 ? <Text>{d.text2}</Text> : null}</Inline>
                  <NavLink to={`/collection/${id}/settings`}>{"Change"}</NavLink>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
