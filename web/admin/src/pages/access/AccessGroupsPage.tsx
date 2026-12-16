// Users & access › Groups (/access/groups).
// Data: access.listGroups, access.syncNow.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { GroupsRow } from "../../api/types/access";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsGroups: Column<GroupsRow>[] = [
  { label: "Group", width: "24%", render: (r) => <RichCell text={r.group} bold /> },
  { label: "Source", width: "14%", render: (r) => <RichCell text={r.source} /> },
  { label: "Members", width: "10%", align: "right", render: (r) => <RichCell text={r.members} /> },
  { label: "Scope", width: "16%", render: (r) => <RichCell text={r.scope} /> },
  { label: "Assistants", width: "20%", render: (r) => <RichCell note={r.assistants} /> },
  { label: "Template", width: "16%", render: (r) => <RichCell text={r.template} /> },
];

export default function AccessGroupsPage() {
  const qGroups = useApiQuery(api.listGroups);
  return (
    <Section>
      <PageHeader
        title={"Groups"}
        subtitle={"Directory groups decide which assistants, collections and tools people get."}
        actions={
          <>
            <ActionButton ep={api.syncNow} label={"Sync now"} />
          </>
        }
      />
      <DataTable query={qGroups} columns={colsGroups} />
    </Section>
  );
}
