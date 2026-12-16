// AI gateway › Request log (/gateway/requests).
// Data: gateway.listRequests, gateway.exportAction.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import type { RequestsRow } from "../../api/types/gateway";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, SearchBox, Section } from "../../components";

const colsRequests: Column<RequestsRow>[] = [
  { label: "Time", width: "9%", render: (r) => <RichCell text={r.time} /> },
  { label: "Request", width: "11%", render: (r) => <RichCell text={r.request} code /> },
  { label: "App", width: "17%", render: (r) => <RichCell text={r.app} /> },
  { label: "Dept", width: "12%", render: (r) => <RichCell text={r.dept} /> },
  { label: "Route → model", width: "21%", render: (r) => <RichCell text={r.routeModel} /> },
  { label: "Tokens", width: "10%", align: "right", render: (r) => <RichCell text={r.tokens} /> },
  { label: "Latency", width: "8%", align: "right", render: (r) => <RichCell text={r.latency} /> },
  { label: "Status", width: "6%", align: "right", render: (r) => <RichCell status={r.status} /> },
  { label: "Cost", width: "6%", align: "right", render: (r) => <RichCell text={r.cost} /> },
];

export default function GatewayRequestsPage() {
  const qRequests = useApiQuery(api.listRequests);
  return (
    <Section>
      <PageHeader
        title={"Request log"}
        subtitle={"Every call through the gateway. Prompts are stored masked."}
        actions={
          <>
            <ActionButton ep={api.exportAction} label={"Export"} />
          </>
        }
      />
      <SearchBox placeholder={"Search request ID, app, department or model"} />
      <DataTable query={qRequests} columns={colsRequests} />
    </Section>
  );
}
