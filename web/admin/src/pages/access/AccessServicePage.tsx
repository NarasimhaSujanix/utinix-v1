// Users & access › Service accounts (/access/service).
// Data: access.listService.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { ServiceRow } from "../../api/types/access";
import type { Column } from "../../components";
import { Callout, DataTable, PageHeader, RichCell, Section, Text } from "../../components";

const colsService: Column<ServiceRow>[] = [
  { label: "Account", width: "17%", render: (r) => <RichCell text={r.account} code /> },
  { label: "Used by", width: "20%", render: (r) => <RichCell text={r.used} /> },
  { label: "Owner", width: "13%", render: (r) => <RichCell text={r.owner} person={r.owner} /> },
  { label: "Can do", width: "22%", render: (r) => <RichCell text={r.canDo} /> },
  { label: "Credential", width: "10%", render: (r) => <RichCell text={r.credential} /> },
  { label: "Rotate by", width: "9%", render: (r) => <RichCell text={r.rotate} trend={r.rotateTrend} /> },
  { label: "Last used", width: "9%", render: (r) => <RichCell text={r.lastUsed} /> },
];

export default function AccessServicePage() {
  const qService = useApiQuery(api.listService);
  return (
    <Section>
      <PageHeader
        title={"Service accounts"}
        subtitle={
          "Non-human identities: scheduled agents, connectors and integrations. Each has a named owner, narrow permissions and a credential that is rotated."
        }
      />
      <DataTable query={qService} columns={colsService} />
      <Callout>
        <Text>
          {
            "Service accounts cannot sign in to the workspace or console, never get admin roles, and are disabled automatically if unused for 90 days."
          }
        </Text>
      </Callout>
    </Section>
  );
}
