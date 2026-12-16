// Integrations › Custom MCP servers (/integrations/custom).
// Data: integrations.listCustom, integrations.registerMcpServer.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/integrations";
import { useApiQuery } from "../../api/hooks";
import type { CustomRow } from "../../api/types/integrations";
import type { Column } from "../../components";
import { ActionButton, Callout, DataTable, PageHeader, RichCell, Section, Text } from "../../components";

const colsCustom: Column<CustomRow>[] = [
  { label: "Server", width: "24%", render: (r) => <RichCell text={r.server} bold /> },
  { label: "Address", width: "26%", render: (r) => <RichCell text={r.address} code /> },
  { label: "Tools", width: "8%", align: "right", render: (r) => <RichCell text={r.tools} /> },
  { label: "Review", width: "16%", render: (r) => <RichCell text={r.review} /> },
  { label: "Available to", width: "14%", render: (r) => <RichCell text={r.available} /> },
  { label: "Health", width: "12%", render: (r) => <RichCell status={r.health} /> },
];

export default function IntegrationsCustomPage() {
  const qCustom = useApiQuery(api.listCustom);
  return (
    <Section>
      <PageHeader
        title={"Custom MCP servers"}
        subtitle={
          "An MCP server on your vendor’s API, or theirs plugged in. Every tool is reviewed before staff can use it."
        }
        actions={
          <>
            <ActionButton ep={api.registerMcpServer} label={"Register MCP server"} variant="primary" />
          </>
        }
      />
      <DataTable query={qCustom} columns={colsCustom} />
      <Callout>
        <Text>
          {
            "MCP servers run inside your network. Utinix checks each tool’s inputs and outputs with Shield and records every call in Pulse."
          }
        </Text>
      </Callout>
    </Section>
  );
}
