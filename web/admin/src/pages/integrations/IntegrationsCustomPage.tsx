// Integrations › Custom MCP servers (/integrations/custom): an MCP server on your vendor’s API, or
// theirs plugged in. Every tool is reviewed before staff can use it.
// Registering one connects it and finds its tools, all off until reviewed; a connected server opens
// its connector page. Data: integrations.listMcpServers, integrations.getMcpServer,
// integrations.reviewMcpServer, connectors.connect, connectors.setToolsOn.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/integrations";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Callout, Heading, Icon, Loadable, Modal, PageHeader, RowTable, Section, SidePanel, StatusChip, Text } from "../../components";
import { ConnectDialog } from "./connectorParts";
import { Kinds } from "./integrationParts";

function ServerPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getMcpServer, { serverId: id });
  const send = useApiSend(api.reviewMcpServer);
  const review = (decision: "approve" | "reject" | "rescan") => { send.send({ decision }, { params: { serverId: id }, done: (r) => r.message }); };
  const pending = q.data?.row.health === "Pending review";
  return (
    <SidePanel open onClose={onClose} title={q.data?.row.name ?? "MCP server"} sub={q.data?.row.address} footer={q.data ? (pending ? <><Button onClick={() => { review("reject"); }}>Reject</Button><Button variant="contained" onClick={() => { review("approve"); }}>Approve tools</Button></> : <Button variant="outlined" onClick={() => { review("rescan"); }}>Re-scan tools</Button>) : undefined}>
      <Loadable query={q}>
        {(d) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={d.row.health} /><Text muted>{d.row.review}</Text></Box>
            <Heading>Tools</Heading>
            <RowTable
              rows={d.tools.map((t) => ({ ...t, id: t.name }))}
              columns={[
                { label: "Tool", width: "40%", render: (t) => <code style={{ fontSize: 13 }}>{t.name}</code> },
                { label: "Kind", width: "20%", render: (t) => <Kinds kinds={[t.kind]} /> },
                { label: "Permission", width: "40%", render: (t) => <Text>{t.permission}</Text> },
              ]}
            />
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

/** Name and address first; then Utinix connects, finds the tools and every one starts off until reviewed. */
function Register({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const [address, setAddress] = useState("https://");
  const [next, setNext] = useState(false);
  const valid = name.trim() && /^https:\/\/.+/.test(address.trim());
  if (next) return <ConnectDialog name={name.trim()} category="Custom MCP" custom address={address.trim()} onClose={onClose} />;
  return (
    <Modal open onClose={onClose} title="Register an MCP server" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!valid} onClick={() => { setNext(true); }}>Next</Button></>}>
      <TextField label="Name" placeholder="e.g. Land records system" value={name} onChange={(e) => { setName(e.target.value); }} />
      <TextField label="Address (inside your network)" placeholder="https://mcp.internal/land" value={address} onChange={(e) => { setAddress(e.target.value); }} />
      <Text muted>Tools are discovered next. Every tool of a custom server starts off until you review it.</Text>
    </Modal>
  );
}

export default function IntegrationsCustomPage() {
  const q = useApiQuery(api.listMcpServers);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const nav = useNavigate();
  return (
    <Section>
      <PageHeader title="Custom MCP servers" subtitle="An MCP server on your vendor’s API, or theirs plugged in. Every tool is reviewed before staff can use it." actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>Register MCP server</Button>} />
      <Loadable query={q}>
        {(d) => (
          <RowTable
            rows={d.items}
            onRowClick={(m) => { if (m.connectorId) void nav(`/integrations/c/${m.connectorId}`); else setOpen(m.id); }}
            rowLabel={(m) => `Open ${m.name}`}
            columns={[
              { label: "Server", width: "24%", render: (m) => <b style={{ fontSize: 13 }}>{m.name}</b> },
              { label: "Address", width: "26%", render: (m) => <code style={{ fontSize: 13 }}>{m.address}</code> },
              { label: "Tools", width: "8%", align: "right", render: (m) => m.tools },
              { label: "Review", width: "16%", render: (m) => <Text>{m.review}</Text> },
              { label: "Available to", width: "14%", render: (m) => m.availableTo },
              { label: "Health", width: "12%", render: (m) => <StatusChip label={m.health} /> },
            ]}
          />
        )}
      </Loadable>
      <Callout>MCP servers run inside your network. Utinix checks each tool’s inputs and outputs with Shield and records every call in Pulse.</Callout>
      {open ? <ServerPanel id={open} onClose={() => { setOpen(null); }} /> : null}
      {adding ? <Register onClose={() => { setAdding(false); }} /> : null}
    </Section>
  );
}
