// Users & access › Service accounts (/access/service).
// Non-human identities: a row opens a side panel (owner, rotate, disable); new ones pick what they
// can do from the tool library.
// Data: access.listServiceAccounts, access.createServiceAccount, access.updateServiceAccount,
// access.rotateServiceAccount.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ServiceAccount, ServiceAccountsView } from "../../api/types/access";
import type { Column } from "../../components";
import { Callout, CheckRow, ConfirmDialog, Hint, Icon, IconBox, KeyValues, Label, Loadable, Modal, PageHeader, PersonAvatar, RowTable, Section, SidePanel, StatusChip, Text } from "../../components";

function NewAccount({ view, onClose }: { view: ServiceAccountsView; onClose: () => void }) {
  const [name, setName] = useState("");
  const [usedBy, setUsedBy] = useState("");
  const [ownerId, setOwner] = useState(view.owners[0]?.id ?? "");
  const [credential, setCredential] = useState(view.credentials[0] ?? "");
  const [canDo, setCanDo] = useState<string[]>([]);
  const save = useApiSend(api.createServiceAccount);
  return (
    <Modal open wide onClose={onClose} title="New service account" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={save.pending} onClick={() => { save.send({ name, usedBy, ownerId, credential, canDo }, { done: (r) => `${r.name} created · credential stored in the vault`, then: onClose }); }}>Create</Button></>}>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label="Account name" placeholder="e.g. svc-agent-meter-exceptions" value={name} onChange={(e) => { setName(e.target.value); }} />
        <TextField label="Used by" placeholder="e.g. Agent · Meter exception triage" value={usedBy} onChange={(e) => { setUsedBy(e.target.value); }} />
        <TextField select label="Owner" value={ownerId} onChange={(e) => { setOwner(e.target.value); }}>{view.owners.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}</TextField>
        <TextField select label="Credential" value={credential} onChange={(e) => { setCredential(e.target.value); }}>{view.credentials.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>What it can do</Label>
        <Box sx={{ maxHeight: 220, overflow: "auto", border: 1, borderColor: "divider", borderRadius: "10px", px: 1.25 }}>
          {view.tools.map((t) => {
            const v = `${t.name}${t.kind === "Read" ? " (read)" : ""}`;
            return (
              <CheckRow key={t.name} checked={canDo.includes(v)} onChange={(on) => { setCanDo((cur) => (on ? [...cur, v] : cur.filter((x) => x !== v))); }}>
                {t.name} <Text muted>{t.system} · {t.kind}</Text>
              </CheckRow>
            );
          })}
        </Box>
        <Hint>Write actions by a service account still need a person’s approval.</Hint>
      </Box>
    </Modal>
  );
}

function AccountPanel({ a, view, onClose }: { a: ServiceAccount; view: ServiceAccountsView; onClose: () => void }) {
  const [ownerId, setOwner] = useState(a.ownerId);
  const [confirm, setConfirm] = useState<"rotate" | "toggle" | null>(null);
  const update = useApiSend(api.updateServiceAccount);
  const rotate = useApiSend(api.rotateServiceAccount);
  const off = a.enabled;
  return (
    <SidePanel
      open
      onClose={onClose}
      title={a.name}
      sub={a.usedBy}
      icon={<IconBox icon="plug" tone="sec" />}
      footer={
        <>
          <Button color={off ? "error" : "inherit"} onClick={() => { setConfirm("toggle"); }}>{off ? "Disable" : "Enable"}</Button>
          <Button startIcon={<Icon name="retry" fontSize="small" />} onClick={() => { setConfirm("rotate"); }}>Rotate now</Button>
          <Box sx={{ flex: 1 }} />
          <Button variant="contained" loading={update.pending} onClick={() => { update.send({ ownerId }, { params: { accountId: a.id }, done: (r) => (ownerId !== a.ownerId ? `Owner changed to ${r.owner} · recorded in audit log` : "No changes"), then: onClose }); }}>Save</Button>
        </>
      }
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <StatusChip label={a.enabled ? "Active" : "Disabled"} tone={a.enabled ? "ok" : "mut"} />
        <Text muted>Last used {a.lastUsed}</Text>
      </Box>
      <KeyValues items={[{ label: "Can do", value: a.canDo }, { label: "Credential", value: a.credential }, { label: "Rotate by", value: a.rotateBy }]} />
      <TextField select label="Owner" value={ownerId} onChange={(e) => { setOwner(e.target.value); }} helperText="The owner is asked every quarter whether it is still needed.">
        {view.owners.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}
      </TextField>
      <Callout>It can’t sign in to the workspace or console and never gets an admin role.</Callout>
      <ConfirmDialog
        open={confirm === "rotate"}
        title="Rotate the credential now?"
        text={`A new ${a.credential.toLowerCase()} is issued and stored in the vault. The old one keeps working for 24 hours so nothing breaks.`}
        confirm="Rotate"
        danger={false}
        pending={rotate.pending}
        onClose={() => { setConfirm(null); }}
        onConfirm={() => { rotate.send({}, { params: { accountId: a.id }, done: (r) => `${r.name} rotated · old credential valid for 24 h`, then: () => { setConfirm(null); onClose(); } }); }}
      />
      <ConfirmDialog
        open={confirm === "toggle"}
        title={`${off ? "Disable" : "Enable"} ${a.name}?`}
        text={off ? `${a.usedBy} stops working at once.` : `${a.usedBy} can run again.`}
        confirm={off ? "Disable" : "Enable"}
        danger={off}
        pending={update.pending}
        onClose={() => { setConfirm(null); }}
        onConfirm={() => { update.send({ enabled: !off }, { params: { accountId: a.id }, done: (r) => `${r.name} ${off ? "disabled" : "enabled"} · recorded in audit log`, then: () => { setConfirm(null); onClose(); } }); }}
      />
    </SidePanel>
  );
}

export default function AccessServicePage() {
  const q = useApiQuery(api.listServiceAccounts);
  const [creating, setCreating] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const columns: Column<ServiceAccount>[] = [
    { label: "Account", width: "17%", render: (a) => <Box><Box component="code" sx={{ fontSize: 12 }}>{a.name}</Box>{a.enabled ? null : <> <StatusChip label="Disabled" tone="mut" /></>}</Box> },
    { label: "Used by", width: "20%", render: (a) => a.usedBy },
    { label: "Owner", width: "13%", render: (a) => <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, fontSize: 13 }}><PersonAvatar name={a.owner} size={22} />{a.owner}</Box> },
    { label: "Can do", width: "22%", render: (a) => <Text>{a.canDo}</Text> },
    { label: "Credential", width: "10%", render: (a) => <Text>{a.credential}</Text> },
    { label: "Rotate by", width: "9%", render: (a) => <Text>{a.rotateBy}</Text> },
    { label: "Last used", width: "9%", render: (a) => <Text>{a.lastUsed}</Text> },
  ];
  return (
    <Section>
      <PageHeader
        title="Service accounts"
        subtitle="Non-human identities: scheduled agents, connectors and integrations. Each has a named owner, narrow permissions and a credential that is rotated."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }} disabled={!q.data}>New service account</Button>}
      />
      <Loadable query={q}>
        {(v) => {
          const panel = open ? v.items.find((a) => a.id === open) : undefined;
          return (
            <>
              <RowTable rows={v.items} columns={columns} onRowClick={(a) => { setOpen(a.id); }} rowLabel={(a) => `Open ${a.name}`} />
              <Callout>Service accounts cannot sign in to the workspace or console, never get admin roles, and are disabled automatically if unused for 90 days.</Callout>
              {panel ? <AccountPanel key={panel.id} a={panel} view={v} onClose={() => { setOpen(null); }} /> : null}
              {creating ? <NewAccount view={v} onClose={() => { setCreating(false); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
