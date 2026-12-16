// User › activity (/user/:id/activity).
// Data: access.getUserActivity, access.listUserActivity, access.signOutEverywhere4, access.suspend4, access.extendAccount2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { UserActivityRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  ItemList,
  Loadable,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
} from "../../components";

const colsActivity: Column<UserActivityRow>[] = [
  { label: "When", width: "16%", render: (r) => <RichCell text={r.when} /> },
  { label: "What", width: "44%", render: (r) => <RichCell text={r.what} /> },
  { label: "Where", width: "22%", render: (r) => <RichCell text={r.where} /> },
  { label: "Result", width: "18%", render: (r) => <RichCell status={r.result} /> },
];

export default function UserActivityPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getUserActivity, { userId: id });
  const qActivity = useApiQuery(api.listUserActivity, { userId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/users" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton ep={api.signOutEverywhere4} params={{ userId: id }} label={"Sign out everywhere"} />
                  <ActionButton ep={api.suspend4} params={{ userId: id }} label={"Suspend"} variant="danger" />
                  <ActionButton ep={api.extendAccount2} params={{ userId: id }} label={"Extend account"} />
                </>
              }
            />
            <ItemList items={d.items} />
            <PageTabs
              tabs={[
                { label: "Overview", to: `/user/${id}/overview` },
                { label: "Effective access", to: `/user/${id}/access` },
                { label: "Sign-in & devices", to: `/user/${id}/signin` },
                { label: "Activity", to: `/user/${id}/activity` },
                { label: "History", to: `/user/${id}/history` },
              ]}
            />
            <DataTable query={qActivity} columns={colsActivity} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
