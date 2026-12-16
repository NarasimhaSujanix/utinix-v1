// User › access (/user/:id/access).
// Data: access.getUserAccess, access.listUserAccess, access.signOutEverywhere2, access.suspend2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { UserAccessRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
  Text,
} from "../../components";

const colsAccess: Column<UserAccessRow>[] = [
  { label: "What", width: "30%", render: (r) => <RichCell text={r.what} /> },
  { label: "Access", width: "22%", render: (r) => <RichCell status={r.access} /> },
  { label: "Because of", width: "48%", render: (r) => <RichCell text={r.because} /> },
];

export default function UserAccessPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getUserAccess, { userId: id });
  const qAccess = useApiQuery(api.listUserAccess, { userId: id });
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
                  <ActionButton ep={api.signOutEverywhere2} params={{ userId: id }} label={"Sign out everywhere"} />
                  <ActionButton ep={api.suspend2} params={{ userId: id }} label={"Suspend"} variant="danger" />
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
            <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
            <DataTable query={qAccess} columns={colsAccess} />
            <NavButton to={"/access/tester"} label={"Open in permission tester"} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
