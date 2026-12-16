// AI gateway › Apps & keys (/gateway/keys).
// Data: gateway.listKeys, gateway.createKey.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import type { KeysRow } from "../../api/types/gateway";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsKeys: Column<KeysRow>[] = [
  { label: "App", width: "22%", render: (r) => <RichCell text={r.app} bold /> },
  { label: "Key", width: "14%", render: (r) => <RichCell text={r.key} code /> },
  { label: "Routes", width: "20%", render: (r) => <RichCell text={r.routes} /> },
  { label: "Rate limit", width: "10%", render: (r) => <RichCell text={r.rateLimit} /> },
  { label: "Charged to", width: "14%", render: (r) => <RichCell text={r.charged} /> },
  { label: "Last used", width: "10%", render: (r) => <RichCell text={r.lastUsed} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function GatewayKeysPage() {
  const qKeys = useApiQuery(api.listKeys);
  return (
    <Section>
      <PageHeader
        title={"Apps & keys"}
        subtitle={
          "Each app gets its own key with the routes, limits and budget it needs. Keys are held by IT, never by vendors."
        }
        actions={
          <>
            <ActionButton ep={api.createKey} label={"Create key"} variant="primary" />
          </>
        }
      />
      <DataTable query={qKeys} columns={colsKeys} />
    </Section>
  );
}
