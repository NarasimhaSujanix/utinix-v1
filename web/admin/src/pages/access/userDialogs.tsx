// Dialogs shared by Users, Create & onboard and a person's page: CSV import, the activation
// link for a new local account, and inviting from the directory.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import ListSubheader from "@mui/material/ListSubheader";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useRef, useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiSend } from "../../api/hooks";
import type { Activation, ImportRow, UsersView } from "../../api/types/access";
import type { Column } from "../../components";
import { Icon, IconBox, Modal, RowTable, Text, useNotify } from "../../components";

const importColumns: Column<ImportRow & { id: string }>[] = [
  { label: "Row", width: "8%", render: (r) => r.row },
  { label: "Name", width: "24%", render: (r) => r.name },
  { label: "Email / mobile", width: "28%", render: (r) => r.contact },
  { label: "Check", width: "40%", render: (r) => <Box component="span" sx={{ color: r.ready ? "success.main" : "error.main" }}>{r.check}</Box> },
];

export function ImportUsers({ onClose }: { onClose: () => void }) {
  const [csv, setCsv] = useState<{ text: string; sample: boolean } | null>(null);
  const [rows, setRows] = useState<ImportRow[] | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const run = useApiSend(api.importUsers);
  const notify = useNotify();
  const check = (text: string, sample: boolean) => {
    setCsv({ text, sample });
    run.send({ csv: text, sample, create: false }, { then: (r) => { setRows(r.rows); } });
  };
  const ready = rows?.filter((r) => r.ready).length ?? 0;
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="Import users from CSV"
      footer={
        <>
          <Button startIcon={<Icon name="dl" fontSize="small" />} onClick={() => { notify("Template downloaded"); }}>Download template</Button>
          <Button variant="text" onClick={() => { check("", true); }}>Use sample</Button>
          <Button
            variant="contained"
            disabled={!csv || !ready}
            loading={run.pending}
            onClick={() => { if (csv) run.send({ csv: csv.text, sample: csv.sample, create: true }, { done: (r) => `${String(r.created)} accounts created · activation links sent`, then: onClose }); }}
          >
            Create {ready || ""} account{ready === 1 ? "" : "s"}
          </Button>
        </>
      }
    >
      <Text muted>For many local accounts at once, such as a new batch of meter readers. Columns: name, email, mobile, id, department, office, organisation, sponsor email, end date, template.</Text>
      <Box component="label" sx={{ display: "flex", alignItems: "center", gap: 1.75, p: 1.75, border: "1.5px dashed", borderColor: "divider", borderRadius: "14px", cursor: "pointer" }}>
        <input
          ref={file}
          type="file"
          accept=".csv"
          hidden
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void f.text().then((t) => { check(t, false); }); }}
        />
        <IconBox icon="upload" />
        <Box><Box component="b" sx={{ display: "block", fontSize: 13 }}>Choose a CSV file</Box><Text muted>Or use the sample to see the checks</Text></Box>
      </Box>
      {rows ? <RowTable rows={rows.map((r) => ({ ...r, id: String(r.row) }))} columns={importColumns} /> : null}
    </Modal>
  );
}

export function ActivationSent({ a, onClose }: { a: Activation; onClose: () => void }) {
  const notify = useNotify();
  return (
    <Modal
      open
      onClose={onClose}
      title="Activation sent"
      footer={
        <>
          <Button startIcon={<Icon name="copy" fontSize="small" />} onClick={() => { void navigator.clipboard.writeText(a.link).then(() => { notify("Link copied"); }); }}>Copy link</Button>
          <Button variant="contained" onClick={onClose}>Done</Button>
        </>
      }
    >
      <Box sx={{ fontSize: 14 }}>{a.name}’s account is ready. The link works once and expires in 72 hours.</Box>
      <Card variant="outlined" sx={{ p: 1.5, display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Text muted>Activation link</Text>
        <Box component="code" sx={{ fontSize: 12, wordBreak: "break-all" }}>{a.link}</Box>
        <Text muted>One-time code for the first sign-in: <b>{a.code}</b></Text>
      </Card>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><Icon name="mail" fontSize="small" />Sent to {a.sentTo}</Box>
    </Modal>
  );
}

export function InviteUsers({ view, onClose }: { view: UsersView; onClose: () => void }) {
  const [emails, setEmails] = useState("");
  const [group, setGroup] = useState(view.groups[0]?.name ?? "");
  const roles = [...view.roles].reverse();
  const [role, setRole] = useState(roles[0] ?? "Member");
  const send = useApiSend(api.inviteUsers);
  const byDept = new Map<string, string[]>();
  for (const g of view.groups) byDept.set(g.department, [...(byDept.get(g.department) ?? []), g.name]);
  return (
    <Modal
      open
      onClose={onClose}
      title="Invite from the directory"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" loading={send.pending} onClick={() => { send.send({ emails: emails.split(/[\s,;]+/).filter(Boolean), group, role }, { done: (r) => r.message, then: onClose }); }}>Send invites</Button>
        </>
      }
    >
      <TextField label="Email addresses" multiline minRows={3} placeholder="One per line. Must exist in your directory." value={emails} onChange={(e) => { setEmails(e.target.value); }} />
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField select label="Add to group" value={group} onChange={(e) => { setGroup(e.target.value); }}>
          {[...byDept].flatMap(([d, gs]) => [<ListSubheader key={`h-${d}`}>{d}</ListSubheader>, ...gs.map((g) => <MenuItem key={g} value={g}>{g}</MenuItem>)])}
        </TextField>
        <TextField select label="Admin role" value={role} onChange={(e) => { setRole(e.target.value); }}>
          {roles.map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}
        </TextField>
      </Box>
      <Text muted>Most people arrive automatically by directory sync. Invite only for early access.</Text>
    </Modal>
  );
}
