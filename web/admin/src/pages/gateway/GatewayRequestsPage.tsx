// AI gateway › Request log (/gateway/requests): every call through the gateway; a row opens tokens,
// latency, status, cost and the masked prompt.
// Data: gateway.listGatewayRequests, gateway.getGatewayRequest, gateway.exportGatewayRequests.
import Box from "@mui/material/Box";
import { useState } from "react";
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import { isLive, gatewayMock } from "../../config/capabilities";
import { ActionButton, CodeBlock, FilterField, KeyValues, Loadable, NavButton, PageHeader, RowTable, Section, SidePanel, StatusChip, Text } from "../../components";

function RequestPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getGatewayRequest, { requestId: id });
  return (
    <SidePanel open onClose={onClose} title={id} sub={q.data ? `${q.data.request.app} · ${q.data.request.time}` : ""}>
      <Loadable query={q}>
        {({ request: r, statusNote, prompt }) => (
          <>
            <KeyValues items={[
              { label: "Department", value: r.department }, { label: "Route → model", value: r.route },
              { label: "Input tokens", value: r.tokensIn.toLocaleString("en-IN") }, { label: "Output tokens", value: r.tokensOut.toLocaleString("en-IN") },
              { label: "Latency", value: `${String(r.latency)} s` }, { label: "Status", value: statusNote }, { label: "Cost", value: r.cost === null ? "—" : `₹${r.cost.toFixed(2)}` },
            ]} />
            {prompt === null ? <Text muted>Prompt not stored: the gateway log keeps counts, timings and cost only (I-1).</Text> : <><Text bold>Prompt (masked)</Text><CodeBlock>{prompt}</CodeBlock></>}
            {isLive("/monitoring/traces") ? <Box><NavButton to="/monitoring/traces" label="Open trace" icon="layers" /></Box> : null}
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

export default function GatewayRequestsPage() {
  const [q, setQ] = useState("");
  const list = useApiQuery(api.listGatewayRequests, undefined, { q });
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader title="Request log" subtitle="Every call through the gateway: tokens, latency, status and cost." actions={<ActionButton ep={api.exportGatewayRequests} label="Export" icon="dl" />} />
      <FilterField value={q} onChange={setQ} placeholder={gatewayMock ? "Search request ID, app, department or model" : "Search the latest 200 calls in the last 24 h: request ID, department or model"} />
      <Loadable query={list}>
        {(d) => (
          <RowTable
            rows={d.items}
            empty="No requests match."
            onRowClick={(r) => { setOpen(r.id); }}
            rowLabel={(r) => `Details for ${r.id}`}
            columns={[
              { label: "Time", width: "9%", render: (r) => <Text>{r.time}</Text> },
              { label: "Request", width: "11%", render: (r) => <code style={{ fontSize: 12 }}>{r.id}</code> },
              { label: "App", width: "17%", render: (r) => r.app },
              { label: "Dept", width: "12%", render: (r) => r.department },
              { label: "Route → model", width: "21%", render: (r) => <Text>{r.route}</Text> },
              { label: "Tokens", width: "10%", align: "right", render: (r) => (r.tokensIn + r.tokensOut).toLocaleString("en-IN") },
              { label: "Latency", width: "8%", align: "right", render: (r) => `${String(r.latency)} s` },
              { label: "Status", width: "6%", align: "right", render: (r) => <StatusChip label={String(r.status)} tone={r.statusTone ?? (r.status === 200 ? "ok" : "err")} /> },
              { label: "Cost", width: "6%", align: "right", render: (r) => (r.cost === null ? "—" : `₹${r.cost.toFixed(2)}`) },
            ]}
          />
        )}
      </Loadable>
      {open ? <RequestPanel id={open} onClose={() => { setOpen(null); }} /> : null}
    </Section>
  );
}
