// Collection › overview (/collection/:id).
// Data: knowledge.getCollectionOverview, knowledge.listCollectionWaitingReview, knowledge.syncNow, knowledge.addDocuments, knowledge.sync, knowledge.uploadFiles, knowledge.rejectWaitingReview, knowledge.approveWaitingReview, knowledge.maskIndexWaitingReview.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { CollectionWaitingReviewRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import {
  ActionButton,
  Breakdown,
  Crumbs,
  DataTable,
  Heading,
  Inline,
  ItemList,
  KeyValues,
  Loadable,
  NavButton,
  NavLink,
  PageHeader,
  PageTabs,
  Panel,
  RichCell,
  Section,
  Split,
  StatGrid,
  StatusChip,
  Text,
} from "../../components";

export default function CollectionOverviewPage() {
  const { id = "" } = useParams();
  const colsWaitingReview: Column<CollectionWaitingReviewRow>[] = [
    { label: "Document", width: "40%", render: (r) => <RichCell text={r.document} status={r.documentStatus} bold /> },
    { label: "Why", width: "34%", render: (r) => <RichCell text={r.why} /> },
    {
      label: "",
      width: "26%",
      align: "right",
      render: (r) => (
        <Inline>
          <ActionButton ep={api.rejectWaitingReview} params={{ collectionId: id, id: r.id }} label={"Reject"} />
          <ActionButton
            ep={api.approveWaitingReview}
            params={{ collectionId: id, id: r.id }}
            label={"Approve"}
            variant="primary"
          />
          <ActionButton
            ep={api.maskIndexWaitingReview}
            params={{ collectionId: id, id: r.id }}
            label={"Mask and index"}
          />
        </Inline>
      ),
    },
  ];
  const summary = useApiQuery(api.getCollectionOverview, { collectionId: id });
  const qWaitingReview = useApiQuery(api.listCollectionWaitingReview, { collectionId: id });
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
                  <ActionButton ep={api.syncNow} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments}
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
            <StatGrid stats={d.stats} />
            <Split>
              <Section dense>
                <Heading>{"How documents get in"}</Heading>
                <Panel>
                  <Inline>
                    <Text bold>{"SharePoint / OneDrive"}</Text>
                    <Text muted>{"sites/hr › Documents › Policies"}</Text>
                    <StatusChip label={"Healthy"} />
                    <ActionButton ep={api.sync} params={{ collectionId: id }} label={"Sync"} />
                  </Inline>
                  <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
                </Panel>
                <Panel>
                  <Inline>{d.text2 ? <Text>{d.text2}</Text> : null}</Inline>
                  <ActionButton ep={api.uploadFiles} params={{ collectionId: id }} label={"Upload files"} />
                </Panel>
                <Heading>{"Waiting for review"}</Heading>
                <DataTable query={qWaitingReview} columns={colsWaitingReview} />
              </Section>
              <Section dense>
                <Panel
                  title={"Reading quality"}
                  aside={
                    <>
                      <NavLink to={`/collection/${id}/quality`}>{"Details"}</NavLink>
                    </>
                  }
                >
                  <Breakdown items={d.readingQuality} />
                  <ItemList items={d.readingQualityItems} />
                </Panel>
                <Panel title={"About"}>
                  <KeyValues items={d.aboutDetails} />
                </Panel>
                <Panel title={"Used by"}>
                  <Inline>{d.text3 ? <Text>{d.text3}</Text> : null}</Inline>
                  <Inline>{d.text4 ? <Text>{d.text4}</Text> : null}</Inline>
                  <Inline>{d.text5 ? <Text>{d.text5}</Text> : null}</Inline>
                  <NavLink to={"/assistants"}>{"Add to an assistant"}</NavLink>
                </Panel>
                <Panel title={"Try it"}>
                  <Inline>{d.text6 ? <Text muted>{d.text6}</Text> : null}</Inline>
                  <NavButton to={"/access/tester"} label={"Test as a user"} />
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
