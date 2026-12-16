// Vendor › people (/vendor/:id/people).
// Data: access.getVendorPeople, access.listVendorPeople, access.invitePeople2, access.suspendPeople, access.reactivatePeople.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { VendorPeopleRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
} from "../../components";

export default function VendorPeoplePage() {
  const { id = "" } = useParams();
  const colsPeople: Column<VendorPeopleRow>[] = [
    { label: "Person", width: "28%", render: (r) => <RichCell text={r.person} bold /> },
    { label: "Email or mobile", width: "26%", render: (r) => <RichCell text={r.emailMobile} /> },
    { label: "Last active", width: "13%", render: (r) => <RichCell text={r.lastActive} /> },
    { label: "Second factor", width: "10%", render: (r) => <RichCell trend={r.secondFactorTrend} /> },
    { label: "Status", width: "11%", render: (r) => <RichCell status={r.status} /> },
    {
      label: "",
      width: "12%",
      align: "right",
      render: (r) => (
        <Inline>
          <ActionButton ep={api.suspendPeople} params={{ vendorId: id, id: r.id }} label={"Suspend"} />
          <ActionButton ep={api.reactivatePeople} params={{ vendorId: id, id: r.id }} label={"Reactivate"} />
        </Inline>
      ),
    },
  ];
  const summary = useApiQuery(api.getVendorPeople, { vendorId: id });
  const qPeople = useApiQuery(api.listVendorPeople, { vendorId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/vendors" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton
                    ep={api.invitePeople2}
                    params={{ vendorId: id }}
                    label={"Invite people"}
                    variant="primary"
                  />
                </>
              }
            />
            <ItemList items={d.items} />
            <PageTabs
              tabs={[
                { label: "People", to: `/vendor/${id}/people`, badge: "3" },
                { label: "Access", to: `/vendor/${id}/access` },
                { label: "Activity", to: `/vendor/${id}/activity` },
                { label: "Settings", to: `/vendor/${id}/settings` },
              ]}
            />
            <DataTable query={qPeople} columns={colsPeople} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
