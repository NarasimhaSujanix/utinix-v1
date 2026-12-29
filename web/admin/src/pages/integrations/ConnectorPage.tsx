// Integrations › Connectors › one connector (/integrations/c/:id, /tools, /access, /settings).
// Tools: found automatically, each switched on or off for everyone, with whether the person confirms
// first, whether level 3–4 agents may run it unattended, and a daily limit. Who has it: assistants,
// people in their own chats, and agents. Settings: the account it uses, what happens to tools found
// later, the connection and Disconnect.
// Data: connectors.getConnector, connectors.updateTool, connectors.discoverTools, connectors.updateConnector, connectors.disconnect.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Alert from "@mui/material/Alert";
import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import * as api from "../../api/endpoints/connectors";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ConnectorIdentity, ConnectorView, GrantRow, NewToolsRule, Tool } from "../../api/types/connectors";
import { Callout, ConfirmDialog, Crumbs, Heading, Hint, Icon, KeyValues, Label, Loadable, Modal, NavButton, NavLink, PageHeader, PageTabs, Panel, RowTable, Section, StatusChip, Text } from "../../components";
import { GiveDialog, GrantChips, KindChip, RemoveGrant, type GiveProps } from "./connectorParts";

const MASKS = ["Phone", "Email", "Aadhaar", "PAN", "Bank account", "Address"];

function ToolSettings({ t, onClose }: { t: Tool; onClose: () => void }) {
  const send = useApiSend(api.updateTool);
  const [limit, setLimit] = useState(String(t.limit));
  const [masked, setMasked] = useState(t.masked);
  return (
    <Modal open onClose={onClose} title={t.name} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ limit: Number(limit), masked }, { params: { connectorId: t.connectorId, toolId: t.id }, done: (r) => r.message, then: onClose }); }}>Save</Button></>}>
      <Text>{t.does}</Text>
      <TextField type="number" label="Daily limit per person" value={limit} onChange={(e) => { setLimit(e.target.value); }} slotProps={{ htmlInput: { min: 1, max: 10000 } }} />
      <Box>
        <Label>Always hide from answers</Label>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
          {MASKS.map((m) => <FormControlLabel key={m} control={<Checkbox size="small" checked={masked.includes(m)} onChange={(e) => { setMasked((x) => (e.target.checked ? [...x, m] : x.filter((y) => y !== m))); }} />} label={m} />)}
        </Box>
        <Hint>Guardrails already hide Aadhaar, PAN, phone and bank numbers in every answer. These are hidden even before the model sees them.</Hint>
      </Box>
    </Modal>
  );
}

function ToolsTab({ v }: { v: ConnectorView }) {
  const send = useApiSend(api.updateTool);
  const rescan = useApiSend(api.discoverTools);
  const [risky, setRisky] = useState<Tool | null>(null);
  const [adv, setAdv] = useState<Tool | null>(null);
  const c = v.connector;
  const set = (t: Tool, body: { on?: boolean; confirm?: boolean; unattended?: boolean }) => { send.send(body, { params: { connectorId: c.id, toolId: t.id }, done: (r) => r.message }); };
  const toggle = (t: Tool) => { if (!t.on && t.kind === "risky") setRisky(t); else set(t, { on: !t.on }); };
  return (
    <>
      <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <Box sx={{ flex: 1, fontSize: 13, color: "text.secondary" }}>
          Found automatically when {c.name} was connected. Utinix checks for new tools every night (last check {c.lastCheck}). {c.newTools === "auto-read" ? "New read tools turn on by themselves; new writes and risky ones wait for you." : "New tools arrive switched off until you review them."}
        </Box>
        <Button size="small" startIcon={<Icon name="retry" fontSize="small" />} loading={rescan.pending} onClick={() => { rescan.send({}, { params: { connectorId: c.id }, done: (r) => r.message }); }}>Check for new tools</Button>
      </Box>
      <RowTable
        rows={v.tools}
        columns={[
          { label: "Tool", width: "34%", render: (t) => <Box><b style={{ fontSize: 13 }}>{t.name}</b>{t.fresh && !t.on ? <> <StatusChip label="New" tone="warn" /></> : null}<Box sx={{ fontSize: 12, color: "text.secondary" }}>{t.does}{t.fresh && !t.on ? ` · ${t.fresh}` : ""}</Box></Box> },
          { label: "Kind", width: "10%", render: (t) => <KindChip kind={t.kind} /> },
          { label: "On", width: "9%", align: "right", render: (t) => <Switch size="small" checked={t.on} onChange={() => { toggle(t); }} slotProps={{ input: { "aria-label": `${t.name} on` } }} /> },
          { label: "Ask the person first", width: "14%", align: "right", render: (t) => (t.kind === "read" ? <Text muted>—</Text> : <Switch size="small" checked={t.confirm} disabled={t.kind === "risky"} onChange={() => { set(t, { confirm: !t.confirm }); }} slotProps={{ input: { "aria-label": `Ask before ${t.name}` } }} />) },
          { label: "Agents may run it unattended", width: "15%", align: "right", render: (t) => (t.kind === "read" ? <Text muted>Always</Text> : t.kind === "risky" ? <Text muted>Never</Text> : <Switch size="small" checked={t.unattended} onChange={() => { set(t, { unattended: !t.unattended }); }} slotProps={{ input: { "aria-label": `Unattended ${t.name}` } }} />) },
          { label: "Daily limit", width: "10%", align: "right", render: (t) => t.limit },
          { label: "", width: "8%", align: "right", render: (t) => <IconButton size="small" aria-label={`More settings for ${t.name}`} onClick={() => { setAdv(t); }}><Icon name="sliders" fontSize="small" /></IconButton> },
        ]}
      />
      <Callout>Guardrails hide personal data in every result, and every call is recorded against the person’s name. A tool switched off here stops everywhere at once, in assistants, people’s chats and agents.</Callout>
      <ConfirmDialog open={risky !== null} danger={false} title={`Turn on ${risky?.name ?? ""}?`} text="This tool can change or remove records. It will always ask the person first, and agents can never run it unattended." confirm="Turn on" onClose={() => { setRisky(null); }} onConfirm={() => { if (risky) set(risky, { on: true }); setRisky(null); }} />
      {adv ? <ToolSettings t={adv} onClose={() => { setAdv(null); }} /> : null}
    </>
  );
}

function GrantTable({ rows, give, kind, empty, cid }: { rows: GrantRow[]; give: (p: Partial<GiveProps>) => void; kind: "assistant" | "people"; empty: string; cid: string }) {
  return (
    <RowTable
      rows={rows.map((g) => ({ ...g, id: g.to }))}
      empty={empty}
      columns={[
        { label: kind === "assistant" ? "Assistant" : "Who", width: "26%", render: (g) => (kind === "assistant" ? <NavLink to={`/assistant/${g.to.slice(10)}/tools`}>{g.label}</NavLink> : <Box><b style={{ fontSize: 13 }}>{g.label}</b>{g.to.startsWith("group:") ? <Box sx={{ fontSize: 12, color: "text.secondary" }}>{g.note}</Box> : null}</Box>) },
        ...(kind === "people" ? [{ label: "People", width: "10%", align: "right" as const, render: (g: GrantRow) => g.people.toLocaleString("en-IN") }] : []),
        { label: "Tools", width: kind === "assistant" ? "46%" : "48%", render: (g) => <GrantChips g={g} /> },
        ...(kind === "assistant" ? [{ label: "Status", width: "12%", render: (g: GrantRow) => <StatusChip label={g.note} /> }] : []),
        { label: "", width: "16%", align: "right", render: (g) => <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 0.5 }}><Button size="small" onClick={() => { give({ to: g.to, title: `Change ${g.connector.name} for ${g.label}`, ok: "Save" }); }}>Change</Button><RemoveGrant to={g.to} connectorId={cid} connector={g.connector.name} label={g.label} people={kind === "people"} /></Box> },
      ]}
    />
  );
}

function AccessTab({ v }: { v: ConnectorView }) {
  const [giving, setGiving] = useState<Partial<GiveProps> | null>(null);
  const c = v.connector;
  return (
    <>
      {v.sharedRisk ? <Alert severity="warning" icon={<Icon name="alert" fontSize="small" />}>{v.sharedRisk}</Alert> : null}
      <Heading aside={<Button size="small" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setGiving({ kind: "assistant", title: `Give ${c.name}` }); }}>Give to an assistant</Button>}>In assistants</Heading>
      <Text muted>Everyone who can use the assistant can use these tools inside it.</Text>
      <GrantTable rows={v.assistants} give={setGiving} kind="assistant" empty="No assistant has it yet." cid={c.id} />
      <Heading aside={<Button size="small" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setGiving({ kind: "people", title: `Give ${c.name}` }); }}>Give to people</Button>}>In people’s own chats</Heading>
      <Text muted>They see the tools in their chats straight away. Nothing to connect.</Text>
      <GrantTable rows={v.people} give={setGiving} kind="people" empty="Not given to anyone for their own chats." cid={c.id} />
      {v.agents.length ? (
        <>
          <Heading>In agents</Heading>
          <RowTable
            rows={v.agents.map((g) => ({ ...g, id: g.to }))}
            columns={[
              { label: "Agent", width: "30%", render: (g) => <NavLink to={`/agent/${g.to.slice(6)}`}>{g.label}</NavLink> },
              { label: "Tools", width: "54%", render: (g) => <GrantChips g={g} /> },
              { label: "Level", width: "16%", render: (g) => g.note },
            ]}
          />
        </>
      ) : null}
      {giving ? <GiveDialog connectorId={c.id} title={giving.title ?? `Give ${c.name}`} {...giving} onClose={() => { setGiving(null); }} /> : null}
    </>
  );
}

function SettingsTab({ v }: { v: ConnectorView }) {
  const c = v.connector;
  const send = useApiSend(api.updateConnector);
  const disc = useApiSend(api.disconnect);
  const nav = useNavigate();
  const [ident, setIdent] = useState<ConnectorIdentity>(c.identity);
  const [rule, setRule] = useState<NewToolsRule>(c.newTools);
  const [asking, setAsking] = useState(false);
  const opt = (title: string, note: string, rec = false) => <Box><b>{title}</b>{rec ? <> <StatusChip label="Recommended" tone="ok" /></> : null}<Box sx={{ fontSize: 12, color: "text.secondary" }}>{note}</Box></Box>;
  return (
    <>
      <Panel title="Account it uses" outlined>
        <RadioGroup value={ident} onChange={(e) => { setIdent(e.target.value as ConnectorIdentity); }}>
          <FormControlLabel value="user" control={<Radio size="small" />} label={opt("User-level account", `Utinix passes the person’s single sign-on to ${c.name}, so its own permissions apply. Nobody connects anything.`, true)} />
          <FormControlLabel value="service" control={<Radio size="small" />} label={opt("Service-level account", "One account from the secrets vault, for systems without single sign-on. Utinix limits every call to the person’s office and department.")} />
        </RadioGroup>
        <Box><Button size="small" variant="contained" loading={send.pending} onClick={() => { send.send({ identity: ident }, { params: { connectorId: c.id }, done: (r) => r.message }); }}>Save</Button></Box>
      </Panel>
      <Panel title="New tools from this system" outlined>
        <Text muted>Utinix checks every night. Assistants and people given <b>All tools</b> get a new tool as soon as it is on; those given selected tools don’t.</Text>
        <RadioGroup value={rule} onChange={(e) => { setRule(e.target.value as NewToolsRule); }}>
          <FormControlLabel value="review" control={<Radio size="small" />} label={opt("Keep them off until IT reviews them", "They show as New on this page and on the Connectors list.", true)} />
          <FormControlLabel value="auto-read" disabled={c.custom} control={<Radio size="small" />} label={opt("Turn on new read tools automatically", c.custom ? "Not for custom MCP servers: their tools are always reviewed." : "New writes and risky tools still wait for review.")} />
        </RadioGroup>
        <Box><Button size="small" variant="contained" loading={send.pending} onClick={() => { send.send({ newTools: rule }, { params: { connectorId: c.id }, done: (r) => r.message }); }}>Save</Button></Box>
      </Panel>
      <Panel title="Connection" outlined>
        <KeyValues items={[
          { label: "How", value: c.how }, { label: "Address", value: <code style={{ fontSize: 13 }}>{c.address}</code> }, { label: "Credentials", value: c.credentials },
          { label: "Health", value: <StatusChip label={c.health} /> }, { label: "Calls today", value: c.callsToday.toLocaleString("en-IN") },
        ]} />
      </Panel>
      {v.knowledgeSource ? (
        <Panel title="Also a knowledge source" outlined>
          <Text muted>Tools run with each person’s sign-in. To copy documents into collections, Utinix reads with a separate read-only account.</Text>
          <KeyValues items={[{ label: "Reads with", value: v.knowledgeSource.readsWith }, { label: "Collections", value: v.knowledgeSource.collections.join(", ") || "—" }]} />
          <Box><NavButton to="/knowledge/sources" label="Knowledge sources" icon="plug" /></Box>
        </Panel>
      ) : null}
      <Panel title="Disconnect" outlined>
        <Text muted>Every assistant, person and agent loses its tools at once. You can connect it again later.</Text>
        <Box><Button size="small" color="error" variant="outlined" onClick={() => { setAsking(true); }}>Disconnect {c.name}</Button></Box>
      </Panel>
      <ConfirmDialog
        open={asking}
        title={`Disconnect ${c.name}?`}
        text={`${String(v.assistants.length)} assistants, ${String(v.people.length)} people grants and ${String(v.agents.length)} agents lose its tools at once.`}
        confirm="Disconnect"
        pending={disc.pending}
        onClose={() => { setAsking(false); }}
        onConfirm={() => { disc.send(undefined, { params: { connectorId: c.id }, done: (r) => r.message, then: () => { void nav("/integrations/installed"); } }); }}
      />
    </>
  );
}

export default function ConnectorPage() {
  const { id = "" } = useParams();
  const { pathname } = useLocation();
  const tab = pathname.endsWith("/access") ? "access" : pathname.endsWith("/settings") ? "settings" : "tools";
  const q = useApiQuery(api.getConnector, { connectorId: id });
  const [giving, setGiving] = useState(false);
  const nav = useNavigate();
  // Gone (just disconnected, or a stale link): back to the list instead of an error.
  const gone = q.isError && "status" in q.error && q.error.status === 404;
  useEffect(() => { if (gone) void nav("/integrations/installed", { replace: true }); }, [gone, nav]);
  if (gone) return null;
  return (
    <Section>
      <Crumbs items={[{ label: "Integrations", to: "/integrations/installed" }, { label: "Connectors", to: "/integrations/installed" }]} />
      <Loadable query={q}>
        {(v) => {
          const c = v.connector;
          const base = `/integrations/c/${c.id}`;
          return (
            <>
              <PageHeader
                title={c.name}
                subtitle={`${c.category} · ${c.identityLabel}${c.custom ? " · custom MCP server" : ""}`}
                actions={<Button variant="contained" disabled={c.pending} startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setGiving(true); }}>Give to…</Button>}
              />
              <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={c.health} /><Text muted>{v.tools.filter((t) => t.on).length} of {v.tools.length} tools on · {c.usage}</Text></Box>
              {c.pending ? <Callout>This custom server is waiting for its first review. Turn on the tools you approve; until then it cannot be given to anyone.</Callout> : null}
              <PageTabs tabs={[{ label: "Tools", to: base, badge: String(v.tools.length) }, { label: "Who has it", to: `${base}/access` }, { label: "Settings", to: `${base}/settings` }]} />
              {tab === "access" ? <AccessTab v={v} /> : tab === "settings" ? <SettingsTab v={v} /> : <ToolsTab v={v} />}
              {giving ? <GiveDialog connectorId={c.id} title={`Give ${c.name}`} onClose={() => { setGiving(false); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
