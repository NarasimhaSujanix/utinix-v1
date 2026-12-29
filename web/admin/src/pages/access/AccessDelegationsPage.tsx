// Users & access › Delegations (/access/delegations).
// Leave cover and additional charge: create one (who, what, when, why) and end one early.
// Data: access.listDelegations, access.createDelegation, access.endDelegation.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { Delegation, DelegationsView } from "../../api/types/access";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, Icon, Loadable, Modal, PageHeader, RowTable, Section, StatusChip, Text } from "../../components";

function NewDelegation({ view, onClose }: { view: DelegationsView; onClose: () => void }) {
  const [fromId, setFrom] = useState(view.people[0]?.id ?? "");
  const [toId, setTo] = useState(view.people[1]?.id ?? "");
  const [what, setWhat] = useState(view.scopes[0] ?? "");
  const [assistants, setAssistants] = useState<string[]>([]);
  const [starts, setStarts] = useState("2026-12-22");
  const [ends, setEnds] = useState("");
  const [reason, setReason] = useState("");
  const save = useApiSend(api.createDelegation);
  const first = (id: string) => view.people.find((p) => p.id === id)?.name.split(" ")[0] ?? "";
  return (
    <Modal
      open
      onClose={onClose}
      title="New delegation"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" loading={save.pending} onClick={() => { save.send({ fromId, toId, what, assistants, starts, ends, reason }, { done: () => `Delegation created · ${first(fromId)} and ${first(toId)} told`, then: onClose }); }}>Create</Button>
        </>
      }
    >
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField select label="From (on leave or away)" value={fromId} onChange={(e) => { setFrom(e.target.value); }}>{view.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}</TextField>
        <TextField select label="To (acts for them)" value={toId} onChange={(e) => { setTo(e.target.value); }}>{view.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}</TextField>
      </Box>
      <TextField select label="What" value={what} onChange={(e) => { setWhat(e.target.value); }}>{view.scopes.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}</TextField>
      {what === "Chosen assistants" ? (
        <Box>
          {view.assistants.map((a) => (
            <FormControlLabel key={a} control={<Checkbox size="small" checked={assistants.includes(a)} onChange={(e) => { setAssistants((cur) => (e.target.checked ? [...cur, a] : cur.filter((x) => x !== a))); }} />} label={a} sx={{ mr: 1.5, "& .MuiFormControlLabel-label": { fontSize: 13 } }} />
          ))}
        </Box>
      ) : null}
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField type="date" label="From" value={starts} onChange={(e) => { setStarts(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField type="date" label="To" value={ends} onChange={(e) => { setEnds(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} helperText="Leave empty for an open-ended additional charge." />
      </Box>
      <TextField label="Reason or office order" placeholder="e.g. OO-31/2026" value={reason} onChange={(e) => { setReason(e.target.value); }} />
    </Modal>
  );
}

export default function AccessDelegationsPage() {
  const q = useApiQuery(api.listDelegations);
  const [creating, setCreating] = useState(false);
  const [ending, setEnding] = useState<Delegation | null>(null);
  const end = useApiSend(api.endDelegation);
  const columns: Column<Delegation>[] = [
    { label: "From", width: "16%", render: (d) => <Box><b>{d.from}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{d.fromUnit}</Box></Box> },
    { label: "To", width: "15%", render: (d) => d.to },
    { label: "What", width: "24%", render: (d) => <Text>{d.what}</Text> },
    { label: "When", width: "15%", render: (d) => <Text>{d.when}</Text> },
    { label: "Why", width: "16%", render: (d) => <Text>{d.why}</Text> },
    {
      label: "Status",
      width: "14%",
      render: (d) => (
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
          <StatusChip label={d.status} tone={d.status === "Active" ? "ok" : "mut"} />
          {d.status !== "Ended" ? <Button size="small" onClick={() => { setEnding(d); }}>End</Button> : null}
        </Box>
      ),
    },
  ];
  return (
    <Section>
      <PageHeader
        title="Delegations"
        subtitle="Leave cover and additional charge. The delegate acts with the other officer’s access for a set time; every action is recorded as “on behalf of”."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }} disabled={!q.data}>New delegation</Button>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <RowTable rows={v.items} columns={columns} />
            <Callout>People can set up their own leave cover from the workspace (Settings › Profile). Admins can also create one from an office order. Delegations never include admin roles.</Callout>
            {creating ? <NewDelegation view={v} onClose={() => { setCreating(false); }} /> : null}
          </>
        )}
      </Loadable>
      <ConfirmDialog
        open={ending !== null}
        title="End this delegation?"
        text={ending ? `${ending.to} stops acting for ${ending.from} now. Actions already taken stay recorded as “on behalf of”.` : ""}
        confirm="End now"
        danger={false}
        pending={end.pending}
        onClose={() => { setEnding(null); }}
        onConfirm={() => { if (ending) end.send({}, { params: { delegationId: ending.id }, done: () => "Delegation ended · both officers told", then: () => { setEnding(null); } }); }}
      />
    </Section>
  );
}
