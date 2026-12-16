// Collection › access (/collection/:id/access).
// Data: knowledge.getCollectionAccess, knowledge.updateCollectionSettings2, knowledge.syncNow6, knowledge.addDocuments6, knowledge.addGroup.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  SettingCheck,
  SettingRow,
  SettingSelect,
  SettingSwitch,
  StatusChip,
} from "../../components";

export default function CollectionAccessPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getCollectionAccess, { collectionId: id });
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
                  <ActionButton ep={api.syncNow6} params={{ collectionId: id }} label={"Sync now"} />
                  <ActionButton
                    ep={api.addDocuments6}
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
            <Panel title={"Who can find these documents"}>
              <SettingRow
                label={"Mirror each source’s permissions"}
                note={
                  "Everyone in chosen groups Only named people Checked again when an answer is written, so removing someone in SharePoint or Drive takes effect at once. Used for uploads and web pages. For restricted material."
                }
              >
                <SettingCheck
                  ep={api.updateCollectionSettings2}
                  params={{ collectionId: id }}
                  field="mirrorEachSourcePermissions"
                  value={d.settings?.mirrorEachSourcePermissions}
                  label={"Mirror each source’s permissions"}
                />
                <SettingCheck
                  ep={api.updateCollectionSettings2}
                  params={{ collectionId: id }}
                  field="mirrorEachSourcePermissions2"
                  value={d.settings?.mirrorEachSourcePermissions2}
                  label={"Mirror each source’s permissions 2"}
                />
                <SettingCheck
                  ep={api.updateCollectionSettings2}
                  params={{ collectionId: id }}
                  field="mirrorEachSourcePermissions3"
                  value={d.settings?.mirrorEachSourcePermissions3}
                  label={"Mirror each source’s permissions 3"}
                />
              </SettingRow>
            </Panel>
            <Panel title={"Groups"}>
              <Inline>
                <StatusChip label={"Commercial-CO"} />
                <StatusChip label={"Commercial-Div4"} />
                <ActionButton ep={api.addGroup} params={{ collectionId: id }} label={"Add group"} />
              </Inline>
            </Panel>
            <Panel title={"Personal data and sensitivity"}>
              <ItemList items={d.personalDataSensitivityItems} />
              <SettingRow label={"Personal data"} note={"Detected in documents during the check step"}>
                <SettingSelect
                  ep={api.updateCollectionSettings2}
                  params={{ collectionId: id }}
                  field="personalData"
                  value={d.settings?.personalData}
                  label={"Personal data"}
                  options={["Mask in answers", "Hold the document for review"]}
                />
              </SettingRow>
              <SettingRow
                label={"Assistant owners can add documents"}
                note={"Their additions wait for the knowledge owner"}
              >
                <SettingSwitch
                  ep={api.updateCollectionSettings2}
                  params={{ collectionId: id }}
                  field="assistantOwnersCanAdd"
                  value={d.settings?.assistantOwnersCanAdd}
                  label={"Assistant owners can add documents"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
