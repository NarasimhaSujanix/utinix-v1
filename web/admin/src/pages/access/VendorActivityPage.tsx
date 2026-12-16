// Vendor › activity (/vendor/:id/activity).
// Data: access.getVendorActivity, access.listVendorActivity2, access.invitePeople4.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { VendorActivityRow2 } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Crumbs,
  DataTable,
  ItemList,
  Loadable,
  NavLink,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
} from "../../components";

const colsActivity: Column<VendorActivityRow2>[] = [
  { label: "When", width: "14%", render: (r) => <RichCell text={r.when} /> },
  { label: "Person", width: "18%", render: (r) => <RichCell text={r.person} /> },
  { label: "What", width: "46%", render: (r) => <RichCell text={r.what} /> },
  { label: "Result", width: "22%", render: (r) => <RichCell status={r.result} /> },
];

export default function VendorActivityPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getVendorActivity, { vendorId: id });
  const qActivity = useApiQuery(api.listVendorActivity2, { vendorId: id });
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
                    ep={api.invitePeople4}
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
            <DataTable query={qActivity} columns={colsActivity} />
            <NavLink to={"/access/external"}>{"All external activity"}</NavLink>
          </>
        )}
      </Loadable>
    </Section>
  );
}
