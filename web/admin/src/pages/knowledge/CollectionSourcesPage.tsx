// Collection › sources (/collection/:id/sources).
// Data: knowledge.getCollectionSources, knowledge.syncNow3, knowledge.addDocuments3, knowledge.sync2, knowledge.addSource.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  Inline,
  KeyValues,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  StatusChip,
  Text,
} from "../../components";

export default function CollectionSourcesPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getCollectionSources, { collectionId: id });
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
                  <ActionButton ep={api.syncNow3} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments3}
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
                { label: "Documents", to: `/collection/${id}/documents`, badge: "7" },
                { label: "Sources", to: `/collection/${id}/sources`, badge: "1" },
                { label: "Reading quality", to: `/collection/${id}/quality`, badge: "3" },
                { label: "Sync history", to: `/collection/${id}/syncs` },
                { label: "Access", to: `/collection/${id}/access` },
                { label: "Settings", to: `/collection/${id}/settings` },
              ]}
            />
            <Panel>
              <Inline>
                <Text bold>{"SharePoint / OneDrive"}</Text>
                <Text muted>{"sites/operations › Documents › Policies"}</Text>
                <StatusChip label={"Healthy"} />
                <ActionButton ep={api.sync2} params={{ collectionId: id }} label={"Sync"} />
              </Inline>
              <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
              <KeyValues items={d.detailsDetails} />
            </Panel>
            <ActionButton ep={api.addSource} params={{ collectionId: id }} label={"Add a source"} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
