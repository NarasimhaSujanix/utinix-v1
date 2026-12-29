// Knowledge › Sources (/knowledge/sources): the systems collections copy documents from. Each is
// connected once by IT with a read-only account (credentials go to the secrets vault); Utinix also
// reads each file's permissions so people only find what they could open at the source. A row opens
// its settings: test access, change the sign-in, disconnect. Uploads are built in.
// Data: knowledge.listKnowledgeSources, testKnowledgeSource, connectKnowledgeSource, disconnectKnowledgeSource.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { KnowledgeSource, KnowledgeSourceKind } from "../../api/types/knowledge";
import { Callout, Columns, ConfirmDialog, Icon, KeyValues, Label, Loadable, Modal, NavLink, PageHeader, Panel, RowTable, Section, SidePanel, StatusChip, Text } from "../../components";
import { SourceIcon } from "./collectionParts";

/** What each system asks for: the address, the account, the secret, and what to ask the source's admin for. */
const FORMS: Record<KnowledgeSourceKind, { address: [string, string]; account: [string, string]; secret: string; grant?: string[]; hint?: string }> = {
  sharepoint: { address: ["Tenant", "dspdcl.onmicrosoft.com"], account: ["App (client) ID", ""], secret: "Certificate password", grant: ["Sites.Selected (read): only the sites you name", "GroupMember.Read.All: to match SharePoint groups to your directory groups"], hint: "The certificate is stored encrypted in the secrets vault. Certificates are safer than a client secret." },
  gdrive: { address: ["Workspace domain", "dspdcl.example"], account: ["Admin email to act as", "drive-reader@dspdcl.example"], secret: "Service account key", grant: ["drive.readonly", "drive.metadata.readonly: to read sharing", "admin.directory.group.readonly: to match Google groups"] },
  share: { address: ["File servers and paths", "\\\\docs\\regulatory, \\\\fs01\\commercial"], account: ["Domain account", "DSPDCL\\svc-utinix-read"], secret: "Password", hint: "Give the account read access only. Utinix reads from its server inside your network." },
  eoffice: { address: ["API address", "https://eoffice.dspdcl.example/api"], account: ["Client ID (issued by NIC)", ""], secret: "Client secret", hint: "NIC enables read access for the file categories you request." },
  dms: { address: ["Documentum REST address", "https://dms.dspdcl.example/dctm-rest"], account: ["Read-only user", "svc_utinix"], secret: "Password" },
  snow: { address: ["Instance", "https://dspdcl.service-now.com"], account: ["Integration user", "svc-utinix-kb"], secret: "OAuth client secret", hint: "Give the user the knowledge reader role only." },
  web: { address: ["Start pages or sitemaps", "https://commission.example.gov.in/orders"], account: ["Username (only for intranet pages)", ""], secret: "Password (only for intranet pages)", hint: "Pages are read on a schedule and copied, like any other source. Pages that only appear after a search form can’t be read." },
};

function ConnectSource({ kind, name, again, onClose }: { kind: KnowledgeSourceKind; name: string; again: boolean; onClose: () => void }) {
  const f = FORMS[kind];
  const [address, setAddress] = useState(f.address[1]);
  const [account, setAccount] = useState(f.account[1]);
  const [secret, setSecret] = useState("");
  const [perms, setPerms] = useState(kind !== "web");
  const [tested, setTested] = useState<string | null>(null);
  const test = useApiSend(api.testKnowledgeSource);
  const save = useApiSend(api.connectKnowledgeSource);
  const body = { address, account, secret, readPermissions: perms };
  const p = { params: { kind } };
  const edit = <T,>(set: (v: T) => void) => (v: T) => { set(v); setTested(null); };
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={again ? `Change the sign-in for ${name}` : `Connect ${name}`}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button startIcon={<Icon name="check" fontSize="small" />} loading={test.pending} onClick={() => { test.send(body, { ...p, then: (r) => { setTested(r.message); } }); }}>{tested ? "Test again" : "Test access"}</Button>
        <Button variant="contained" disabled={!tested} loading={save.pending} onClick={() => { save.send(body, { ...p, done: (r) => r.message, then: onClose }); }}>Save</Button>
      </>}
    >
      <Text muted>{again ? "The new sign-in replaces the old one after a successful test. Collections keep syncing." : "Done once by IT. Utinix reads with this account and copies documents into your data centre. Nothing is ever written back."}</Text>
      <TextField label={f.address[0]} value={address} onChange={(e) => { edit(setAddress)(e.target.value); }} multiline={kind === "web"} />
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label={f.account[0]} value={account} onChange={(e) => { edit(setAccount)(e.target.value); }} />
        <TextField label={f.secret} type="password" autoComplete="new-password" value={secret} onChange={(e) => { edit(setSecret)(e.target.value); }} helperText="Goes straight to the secrets vault. Never shown again." />
      </Box>
      {f.grant ? <Panel outlined><Label>Ask the {name} admin to grant</Label>{f.grant.map((g) => <Box key={g} component="code" sx={{ fontSize: 12, display: "block" }}>{g}</Box>)}</Panel> : null}
      {f.hint ? <Text muted>{f.hint}</Text> : null}
      {kind !== "web" ? <FormControlLabel control={<Checkbox size="small" checked={perms} onChange={(e) => { edit(setPerms)(e.target.checked); }} />} label={`Read each file’s permissions too, so people only find what they could open in ${name}`} sx={{ "& .MuiFormControlLabel-label": { fontSize: 13 } }} /> : null}
      {tested ? <Callout><b>Access confirmed.</b> {tested}</Callout> : null}
    </Modal>
  );
}

function SourcePanel({ s, onClose, onChange }: { s: KnowledgeSource; onClose: () => void; onChange: () => void }) {
  const test = useApiSend(api.testKnowledgeSource);
  const disc = useApiSend(api.disconnectKnowledgeSource);
  const [asking, setAsking] = useState(false);
  const upload = s.kind === "upload";
  const colls = (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
      <Label>Collections using it</Label>
      {s.collections.length ? s.collections.map((c) => <Box key={c.id} sx={{ display: "flex", fontSize: 13 }}><Box sx={{ flex: 1 }}><NavLink to={`/collection/${c.id}`}>{c.name}</NavLink></Box><Text muted>{c.documents.toLocaleString("en-IN")} docs</Text></Box>) : <Text muted>None yet</Text>}
    </Box>
  );
  return (
    <SidePanel
      open
      onClose={onClose}
      title={s.name}
      sub={upload ? "Built in · no sign-in needed" : s.connected ? "Connected · read only" : "Not connected"}
      icon={<SourceIcon kind={s.kind} />}
      footer={upload ? <Button onClick={onClose}>Close</Button> : s.connected ? <>
        <Button color="error" onClick={() => { setAsking(true); }}>Disconnect</Button><Box sx={{ flex: 1 }} />
        <Button startIcon={<Icon name="check" fontSize="small" />} loading={test.pending} onClick={() => { test.send({ address: "", account: "", readPermissions: s.readsPermissions }, { params: { kind: s.kind }, done: (r) => `Access confirmed · ${r.message}` }); }}>Test access</Button>
        <Button variant="contained" onClick={onChange}>Change sign-in</Button>
      </> : <Button variant="contained" onClick={onChange}>Connect</Button>}
    >
      {upload ? <Text>Files people upload are stored in Utinix’s own store in your data centre. Owners and editors upload directly; anyone else’s additions go to the owner for review. Who can find them is set by the collection’s groups.</Text>
        : s.connected ? <KeyValues items={[
          { label: "Reads with", value: s.readsWith }, { label: "Account", value: s.account }, { label: "Can read", value: s.scope },
          { label: "Permissions", value: s.readsPermissions ? "Read with each file, checked again every 15 minutes" : "Not read · collections use their own groups" },
          { label: "Credentials", value: s.credentials }, { label: "Last test", value: s.lastTest },
        ]} /> : <Text muted>Not connected. Connect it once with a read-only account.</Text>}
      {colls}
      <ConfirmDialog
        open={asking}
        title={`Disconnect ${s.name}?`}
        text={`${String(s.collections.length)} collection${s.collections.length === 1 ? "" : "s"} stop syncing from it. Documents already copied stay searchable until you remove them.`}
        confirm="Disconnect"
        pending={disc.pending}
        onClose={() => { setAsking(false); }}
        onConfirm={() => { disc.send(undefined, { params: { kind: s.kind }, done: (r) => r.message, then: () => { setAsking(false); onClose(); } }); }}
      />
    </SidePanel>
  );
}

export default function KnowledgeSourcesPage() {
  const q = useApiQuery(api.listKnowledgeSources);
  const [open, setOpen] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [connecting, setConnecting] = useState<{ kind: KnowledgeSourceKind; name: string; again: boolean } | null>(null);
  return (
    <Section>
      <PageHeader
        title="Sources"
        subtitle="The systems collections copy documents from. Each is connected once with a read-only account; Utinix also reads each file’s permissions, so people only find what they could open in the source."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setPicking(true); }}>Connect a source system</Button>}
      />
      <Columns cols={3}>
        {[["1 · Connect once", "IT gives Utinix a read-only account for the system. Credentials go into the secrets vault."], ["2 · Copy and index", "Collections pick sites, folders or paths. Documents are copied, read, checked and indexed in your data centre."], ["3 · Keep in step", "Files refresh on the collection’s schedule. Permissions are checked again every 15 minutes."]].map(([t, n]) => <Panel key={t}><b style={{ fontSize: 13 }}>{t}</b><Text muted>{n}</Text></Panel>)}
      </Columns>
      <Loadable query={q}>
        {(v) => {
          const sel = v.items.find((s) => s.kind === open);
          return (
            <>
              <RowTable
                rows={v.items.map((s) => ({ ...s, id: s.kind }))}
                onRowClick={(s) => { setOpen(s.kind); }}
                rowLabel={(s) => `Open ${s.name}`}
                columns={[
                  { label: "System", width: "18%", render: (s) => <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><SourceIcon kind={s.kind} size={28} /><b style={{ fontSize: 13 }}>{s.name}</b></Box> },
                  { label: "Reads with", width: "26%", render: (s) => <Text>{s.readsWith || "—"}</Text> },
                  { label: "Permissions", width: "14%", render: (s) => <Text>{s.kind === "upload" ? "Collection’s groups" : s.connected ? (s.readsPermissions ? "Read from source" : "Not read") : "—"}</Text> },
                  { label: "Collections", width: "10%", align: "right", render: (s) => s.collections.length },
                  { label: "Credentials", width: "20%", render: (s) => <Box sx={{ fontSize: 12 }}>{s.credentials.replace(/^In the secrets vault · /, "")}</Box> },
                  { label: "Status", width: "12%", render: (s) => <StatusChip label={s.connected ? "Connected" : "Not connected"} tone={s.connected ? "ok" : "warn"} /> },
                ]}
              />
              {sel ? <SourcePanel s={sel} onClose={() => { setOpen(null); }} onChange={() => { if (sel.kind !== "upload") setConnecting({ kind: sel.kind, name: sel.name, again: sel.connected }); }} /> : null}
              <Modal open={picking} wide onClose={() => { setPicking(false); }} title="Connect a source system" footer={<Button onClick={() => { setPicking(false); }}>Close</Button>}>
                <Text muted>Pick the system. You give Utinix a read-only account for it once; then any collection can use it.</Text>
                <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { sm: "1fr 1fr" } }}>
                  {[...v.items.filter((s) => s.connected && s.kind !== "upload").map((s) => ({ kind: s.kind as KnowledgeSourceKind, name: s.name, about: s.about, on: true })), ...v.available.map((a) => ({ ...a, on: false }))].map((a) => (
                    <ButtonBase key={a.kind} disabled={a.on} onClick={() => { setPicking(false); setConnecting({ kind: a.kind, name: a.name, again: false }); }} sx={{ display: "flex", flexDirection: "column", alignItems: "stretch", gap: 0.5, p: 1.5, textAlign: "left", border: 1, borderColor: "divider", borderRadius: 2, opacity: a.on ? 0.6 : 1 }}>
                      <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><SourceIcon kind={a.kind} size={28} /><b style={{ fontSize: 13, flex: 1 }}>{a.name}</b>{a.on ? <StatusChip label="Connected" tone="ok" /> : null}</Box>
                      <Box sx={{ fontSize: 12, color: "text.secondary" }}>{a.about}</Box>
                    </ButtonBase>
                  ))}
                </Box>
              </Modal>
            </>
          );
        }}
      </Loadable>
      {connecting ? <ConnectSource {...connecting} onClose={() => { setConnecting(null); }} /> : null}
      <Callout>Utinix never writes back to a source. If an account loses access or its password expires, the collection keeps what it already has and the source shows here as needing attention.</Callout>
    </Section>
  );
}
