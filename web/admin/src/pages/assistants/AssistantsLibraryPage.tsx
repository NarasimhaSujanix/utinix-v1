// Assistants › Library (/assistants).
// Stage cards that filter, search and department filter, the table of assistants, and a dialog
// to create one (blank or from the library). Tabs lead to Staff-built and Owner changes.
// Data: assistants.listAssistants, assistants.createAssistant.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useMemo, useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AssistantRow, AssistantsView, AssistantStage } from "../../api/types/assistants";
import type { Column } from "../../components";
import { FilterField, Icon, Loadable, Modal, PageHeader, PageTabs, PersonAvatar, RowTable, Section, StatusChip, Text, useNotify } from "../../components";

const DOT: Record<AssistantStage, string> = { Live: "success.main", Pilot: "secondary.main", "In testing": "warning.main", "Not started": "text.disabled" };

/** Library / Staff-built / Owner changes, with their counts. */
export function AssistantTabs() {
  const q = useApiQuery(api.listAssistants);
  return (
    <PageTabs tabs={[
      { label: "Library", to: "/assistants" },
      { label: "Staff-built", to: "/assistants/staff", ...(q.data ? { badge: String(q.data.staffBuilt) } : {}) },
      { label: "Owner changes", to: "/assistants/owners", ...(q.data ? { badge: String(q.data.ownerChangesWaiting) } : {}) },
    ]} />
  );
}

const columns: Column<AssistantRow>[] = [
  { label: "Assistant", width: "30%", render: (a) => <Box><b>{a.name}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{a.description}</Box></Box> },
  { label: "Department", width: "13%", render: (a) => a.department },
  {
    label: "Owner", width: "17%",
    render: (a) => (
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
        <PersonAvatar name={a.owner} size={24} />
        <Link component={RouterLink} to={`/user/${a.ownerId}`} onClick={(e) => { e.stopPropagation(); }}>{a.owner}</Link>
      </Box>
    ),
  },
  { label: "Last changed", width: "12%", render: (a) => <Text>{a.changed}</Text> },
  { label: "Users (30d)", width: "9%", align: "right", render: (a) => (a.users ? a.users.toLocaleString("en-IN") : "—") },
  { label: "Test score", width: "9%", align: "right", render: (a) => (a.score ? `${String(a.score)}%` : "—") },
  { label: "Status", width: "10%", render: (a) => <StatusChip label={a.status} /> },
];

function NewAssistant({ v, onClose }: { v: AssistantsView; onClose: () => void }) {
  const depts = [...new Set(v.items.map((a) => a.department))];
  const [f, setF] = useState({ from: "", name: "", department: depts[0] ?? "", ownerId: v.owners[0]?.id ?? "" });
  const send = useApiSend(api.createAssistant);
  const notify = useNotify();
  const navigate = useNavigate();
  const create = () => {
    if (!f.name.trim() && !f.from) { notify("Name the assistant", "info"); return; }
    send.send(f, { done: (r) => r.message, then: (r) => { onClose(); if (r.id) void navigate(`/assistant/${r.id}`); } });
  };
  return (
    <Modal open onClose={onClose} title="New assistant" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={create}>Create</Button></>}>
      <TextField select label="Start from" value={f.from} onChange={(e) => { setF({ ...f, from: e.target.value }); }} slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}>
        <MenuItem value="">Blank assistant</MenuItem>
        {v.templates.map((t) => <MenuItem key={t} value={t}>{t} (library)</MenuItem>)}
      </TextField>
      <TextField label="Name" placeholder="e.g. Land acquisition helper" value={f.name} onChange={(e) => { setF({ ...f, name: e.target.value }); }} />
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField select label="Department" value={f.department} onChange={(e) => { setF({ ...f, department: e.target.value }); }}>{depts.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}</TextField>
        <TextField select label="Owner" value={f.ownerId} onChange={(e) => { setF({ ...f, ownerId: e.target.value }); }}>{v.owners.map((o) => <MenuItem key={o.id} value={o.id}>{o.name}</MenuItem>)}</TextField>
      </Box>
    </Modal>
  );
}

function Library({ v }: { v: AssistantsView }) {
  const navigate = useNavigate();
  const [stage, setStage] = useState<AssistantStage | "All">("All");
  const [dept, setDept] = useState("All departments");
  const [text, setText] = useState("");
  const rows = useMemo(() => {
    const t = text.trim().toLowerCase();
    return v.items.filter((a) => (stage === "All" || a.status === stage) && (dept === "All departments" || a.department === dept) && (!t || `${a.name} ${a.description} ${a.owner}`.toLowerCase().includes(t)));
  }, [v, stage, dept, text]);
  const filtered = stage !== "All" || dept !== "All departments";
  return (
    <>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr", lg: "repeat(4, 1fr)" } }}>
        {v.stages.map((s) => {
          const on = stage === s.stage;
          return (
            <ButtonBase
              key={s.stage}
              aria-pressed={on}
              onClick={() => { setStage(on ? "All" : s.stage); }}
              sx={{ display: "flex", flexDirection: "column", alignItems: "stretch", textAlign: "left", gap: 0.75, p: 2, borderRadius: "16px", border: on ? 2 : 1, borderColor: on ? "primary.main" : "divider", bgcolor: "background.paper" }}
            >
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: DOT[s.stage] }} />
                <Box component="b" sx={{ flex: 1 }}>{s.stage}</Box>
                <Box component="b" sx={{ fontSize: 22 }}>{s.count}</Box>
              </Box>
              <Text muted>{s.note}</Text>
            </ButtonBase>
          );
        })}
      </Box>
      <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5 }}>
        <Box sx={{ flex: "1 1 320px" }}><FilterField value={text} onChange={setText} placeholder="Search name, purpose or owner" /></Box>
        <TextField select size="small" value={dept} onChange={(e) => { setDept(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Department" } }} sx={{ minWidth: 170 }}>
          {["All departments", ...v.departments].map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}
        </TextField>
        {filtered ? <Button size="small" variant="text" onClick={() => { setStage("All"); setDept("All departments"); setText(""); }}>Clear filters</Button> : null}
        <Text muted>{rows.length} of {v.items.length}</Text>
      </Box>
      <RowTable rows={rows} columns={columns} onRowClick={(a) => { void navigate(`/assistant/${a.id}`); }} rowLabel={(a) => `Open ${a.name}`} empty="No assistants match these filters." />
    </>
  );
}

export default function AssistantsLibraryPage() {
  const q = useApiQuery(api.listAssistants);
  const [creating, setCreating] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Assistants"
        subtitle="Ready-made assistants by stage and department. Each has a named owner who keeps its knowledge up to date from the workspace."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} disabled={!q.data} onClick={() => { setCreating(true); }}>New assistant</Button>}
      />
      <AssistantTabs />
      <Loadable query={q}>{(v) => <><Library v={v} />{creating ? <NewAssistant v={v} onClose={() => { setCreating(false); }} /> : null}</>}</Loadable>
    </Section>
  );
}
