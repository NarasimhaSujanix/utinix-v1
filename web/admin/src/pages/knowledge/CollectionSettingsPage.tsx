// Collection › settings (/collection/:id/settings).
// Data: knowledge.getCollectionSettings, knowledge.updateCollectionSettings3, knowledge.syncNow7, knowledge.addDocuments7, knowledge.deleteCollection.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  Inline,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  SettingRow,
  SettingSelect,
  Text,
} from "../../components";

export default function CollectionSettingsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getCollectionSettings, { collectionId: id });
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
                  <ActionButton ep={api.syncNow7} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments7}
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
            <Panel>
              <SettingRow label={"Reading profile"} note={"How Lens splits documents into passages"}>
                <SettingSelect
                  ep={api.updateCollectionSettings3}
                  params={{ collectionId: id }}
                  field="readingProfile"
                  value={d.settings?.readingProfile}
                  label={"Reading profile"}
                  options={[
                    "Policies and circulars",
                    "Legal texts",
                    "Technical manuals",
                    "Scanned forms",
                    "Spreadsheets and tables",
                  ]}
                />
              </SettingRow>
              <Inline>{d.text ? <Text>{d.text}</Text> : null}</Inline>
              <SettingRow label={"Refresh"} note={"Applies to synced sources"}>
                <SettingSelect
                  ep={api.updateCollectionSettings3}
                  params={{ collectionId: id }}
                  field="refresh"
                  value={d.settings?.refresh}
                  label={"Refresh"}
                  options={["Weekly Mon", "Live (change notifications)", "Hourly", "Daily 02:00", "Manual only"]}
                />
              </SettingRow>
              <Inline>{d.text2 ? <Text>{d.text2}</Text> : null}</Inline>
              <Inline>{d.text3 ? <Text>{d.text3}</Text> : null}</Inline>
            </Panel>
            <Panel title={"Delete this collection"}>
              <Inline>{d.text4 ? <Text muted>{d.text4}</Text> : null}</Inline>
              <ActionButton
                ep={api.deleteCollection}
                params={{ collectionId: id }}
                label={"Delete collection"}
                variant="danger"
              />
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
