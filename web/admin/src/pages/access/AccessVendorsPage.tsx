// Users & access › Vendors & partners (/access/vendors).
// Data: access.getVendorsSummary, access.listVendors, access.activity, access.addOrganisation.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { VendorsRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Heading,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsVendors: Column<VendorsRow>[] = [
  {
    label: "Organisation",
    width: "26%",
    render: (r) => <RichCell text={r.organisation} note={r.organisationNote} to={r.to} bold />,
  },
  { label: "Contract", width: "18%", render: (r) => <RichCell text={r.contract} /> },
  { label: "Sponsor", width: "14%", render: (r) => <RichCell text={r.sponsor} person={r.sponsor} /> },
  { label: "Access package", width: "15%", render: (r) => <RichCell status={r.accessPackage} /> },
  { label: "People", width: "7%", align: "right", render: (r) => <RichCell text={r.people} /> },
  { label: "Ends", width: "10%", render: (r) => <RichCell text={r.ends} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function AccessVendorsPage() {
  const summary = useApiQuery(api.getVendorsSummary);
  const qVendors = useApiQuery(api.listVendors);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Vendors & partners"}
              subtitle={
                "People from other organisations who work with you: suppliers, agencies, consultants, auditors. Each organisation has a sponsor, an end date and an access package, and its people sign in to a separate vendor portal."
              }
              actions={
                <>
                  <ActionButton ep={api.activity} label={"Activity"} />
                  <ActionButton ep={api.addOrganisation} label={"Add organisation"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qVendors} columns={colsVendors} />
            <Heading>{"Access packages"}</Heading>
            <Text muted>
              {
                "What each kind of external organisation gets. Packages never include organisation-wide collections, agents, staff chats or admin roles."
              }
            </Text>
            <Columns cols={3}>
              <Panel>
                <Text bold>{"Project collaboration"}</Text>
                <Text muted>{"Suppliers and consultants working on one project"}</Text>
                <ItemList items={d.accessPackagesItems} />
                <Text muted>{"Budget cap ₹ 2,000 a month"}</Text>
              </Panel>
              <Panel>
                <Text bold>{"Support desk"}</Text>
                <Text muted>{"IT and system support partners"}</Text>
                <ItemList items={d.accessPackagesItems2} />
                <Text muted>{"Budget cap ₹ 1,500 a month"}</Text>
              </Panel>
              <Panel>
                <Text bold>{"Field operations"}</Text>
                <Text muted>{"Meter reading and field agencies"}</Text>
                <ItemList items={d.accessPackagesItems3} />
                <Text muted>{"Budget cap ₹ 3,000 a month"}</Text>
              </Panel>
              <Panel>
                <Text bold>{"Auditor – read only"}</Text>
                <Text muted>{"Statutory and internal auditors"}</Text>
                <ItemList items={d.accessPackagesItems4} />
                <Text muted>{"Budget cap ₹ 2,500 a month"}</Text>
              </Panel>
              <Panel>
                <Text bold>{"Application status"}</Text>
                <Text muted>{"Empanelled installers and contractors"}</Text>
                <ItemList items={d.accessPackagesItems5} />
                <Text muted>{"Budget cap ₹ 500 a month"}</Text>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
