// Users & access › Delegations (/access/delegations).
// Data: access.listDelegations, access.createDelegation.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { DelegationsRow } from "../../api/types/access";
import type { Column } from "../../components";
import { ActionButton, Callout, DataTable, PageHeader, RichCell, Section, Text } from "../../components";

const colsDelegations: Column<DelegationsRow>[] = [
  { label: "From", width: "16%", render: (r) => <RichCell text={r.from} note={r.fromNote} bold /> },
  { label: "To", width: "15%", render: (r) => <RichCell text={r.to} /> },
  { label: "What", width: "24%", render: (r) => <RichCell text={r.what} /> },
  { label: "When", width: "15%", render: (r) => <RichCell text={r.when} /> },
  { label: "Why", width: "16%", render: (r) => <RichCell text={r.why} /> },
  { label: "Status", width: "14%", render: (r) => <RichCell status={r.status} /> },
];

export default function AccessDelegationsPage() {
  const qDelegations = useApiQuery(api.listDelegations);
  return (
    <Section>
      <PageHeader
        title={"Delegations"}
        subtitle={
          "Leave cover and additional charge. The delegate acts with the other officer’s access for a set time; every action is recorded as “on behalf of”."
        }
        actions={
          <>
            <ActionButton ep={api.createDelegation} label={"New delegation"} variant="primary" />
          </>
        }
      />
      <DataTable query={qDelegations} columns={colsDelegations} />
      <Callout>
        <Text>
          {
            "People can set up their own leave cover from the workspace (Settings › Profile). Admins can also create one from an office order. Delegations never include admin roles."
          }
        </Text>
      </Callout>
    </Section>
  );
}
