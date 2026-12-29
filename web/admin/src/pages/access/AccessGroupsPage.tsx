// Users & access › Groups (/access/groups).
// Directory groups decide which department people are in and which assistants, collections and
// tools they get. A row opens the group panel; "New local group" makes a group the directory lacks.
// Data: access.listGroups, access.getGroup, access.updateGroup, access.createGroup, access.syncNow.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { Link as RouterLink } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { GroupsRow, GroupsView } from "../../api/types/access";
import type { Column } from "../../components";
import { ActionButton, CheckRow, DataTable, FilterField, Icon, Label, Modal, NavButton, PageHeader, PersonAvatar, Section, Text } from "../../components";
import { GroupPanel } from "./GroupPanel";

const CROSS = "Cross-department";

const columns: Column<GroupsRow>[] = [
  { label: "Group", width: "20%", render: (r) => <Text bold>{r.group}</Text> },
  {
    label: "Department",
    width: "16%",
    render: (r) => (r.department ? <Link component={RouterLink} to="/access/departments" onClick={(e) => { e.stopPropagation(); }}>{r.department}</Link> : <Text muted>All (read-only)</Text>),
  },
  { label: "Source", width: "14%", render: (r) => r.source },
  { label: "Members", width: "9%", align: "right", render: (r) => r.members.toLocaleString("en-IN") },
  { label: "Scope", width: "15%", render: (r) => r.scope },
  { label: "Assistants", width: "26%", render: (r) => <Text muted>{r.note ?? (r.assistants.join(", ") || "—")}</Text> },
];

function NewLocalGroup({ view, onClose }: { view: GroupsView; onClose: () => void }) {
  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [template, setTemplate] = useState(view.templates[0] ?? "");
  const [ends, setEnds] = useState("");
  const [filter, setFilter] = useState("");
  const [members, setMembers] = useState<Set<string>>(new Set());
  const [assistants, setAssistants] = useState<Set<string>>(new Set());
  const create = useApiSend(api.createGroup);
  const flip = (set: Set<string>, id: string, on: boolean) => { const next = new Set(set); if (on) next.add(id); else next.delete(id); return next; };
  const q = filter.trim().toLowerCase();
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="New local group"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="contained"
            loading={create.pending}
            onClick={() => {
              create.send(
                { name, department: department || null, template, ends: ends || null, members: [...members], assistants: [...assistants] },
                { done: (r) => `${r.group} created · ${String(members.size)} member${members.size === 1 ? "" : "s"}, ${String(assistants.size)} assistant${assistants.size === 1 ? "" : "s"} · recorded in audit log`, then: onClose },
              );
            }}
          >
            Create group
          </Button>
        </>
      }
    >
      <Text muted>For a team your directory has no group for, such as a task force or a project cell. Directory groups are better when they exist, because joiners and leavers update them automatically.</Text>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label="Group name" placeholder="e.g. Smart-Meter-Taskforce" value={name} onChange={(e) => { setName(e.target.value); }} autoFocus />
        <TextField select label="Department" value={department} onChange={(e) => { setDepartment(e.target.value); }}>
          <MenuItem value="">{CROSS} (sees every department read-only)</MenuItem>
          {view.departments.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}
        </TextField>
        <TextField select label="Access template" value={template} onChange={(e) => { setTemplate(e.target.value); }}>
          {view.templates.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
        </TextField>
        <TextField type="date" label="Ends on (optional)" value={ends} onChange={(e) => { setEnds(e.target.value); }} helperText="Members are removed automatically on this date." slotProps={{ inputLabel: { shrink: true } }} />
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>Members</Label>
        <FilterField value={filter} onChange={setFilter} placeholder="Filter people" />
        <Box sx={{ maxHeight: 200, overflow: "auto" }}>
          {view.people.filter((p) => !q || `${p.name} ${p.department} ${p.office}`.toLowerCase().includes(q)).map((p) => (
            <CheckRow key={p.id} checked={members.has(p.id)} onChange={(on) => { setMembers((cur) => flip(cur, p.id, on)); }}>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><PersonAvatar name={p.name} size={22} />{p.name} <Text muted>{p.department} · {p.office}</Text></Box>
            </CheckRow>
          ))}
        </Box>
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>Assistants it can use</Label>
        <Box sx={{ display: "flex", flexWrap: "wrap", columnGap: 1.5 }}>
          {view.assistants.filter((a) => a.status !== "Not started").map((a) => (
            <Box key={a.id} sx={{ "& label": { borderBottom: 0 } }}>
              <CheckRow checked={assistants.has(a.id)} onChange={(on) => { setAssistants((cur) => flip(cur, a.id, on)); }}>{a.name}</CheckRow>
            </Box>
          ))}
        </Box>
      </Box>
    </Modal>
  );
}

export default function AccessGroupsPage() {
  const q = useApiQuery(api.listGroups);
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Groups"
        subtitle="Directory groups decide which department people are in and which assistants, collections and tools they get."
        actions={
          <>
            <NavButton to="/access/departments" label="Departments" icon="grid" />
            <ActionButton ep={api.syncNow} label="Sync now" icon="retry" />
            <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }} disabled={!q.data}>New local group</Button>
          </>
        }
      />
      <DataTable query={q} columns={columns} onRowClick={(r) => { setOpen(r.id); }} rowLabel={(r) => `Open ${r.group}`} />
      {open ? <GroupPanel groupId={open} onClose={() => { setOpen(null); }} /> : null}
      {creating && q.data ? <NewLocalGroup view={q.data} onClose={() => { setCreating(false); }} /> : null}
    </Section>
  );
}
