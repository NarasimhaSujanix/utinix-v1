// Users & access › Departments (/access/departments).
// One department list for the whole product: each department is made of directory groups and
// decides which assistants, knowledge and connectors its members see, and whose budget pays.
// Data: access.listDepartments, access.updateDepartment, access.createDepartment.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { DepartmentRow, DepartmentsView } from "../../api/types/access";
import type { Column } from "../../components";
import {
  Callout,
  DataTable,
  Hint,
  Icon,
  IconBox,
  KeyValues,
  Label,
  Modal,
  PageHeader,
  Section,
  SidePanel,
  StatGrid,
  Tags,
  Text,
  ToggleChip,
} from "../../components";
import { chatUrl } from "../../config/links";

const n = (v: number) => v.toLocaleString("en-IN");
const list = (v: string[]) => (v.length ? v.join(", ") : "—");

const columns: Column<DepartmentRow>[] = [
  { label: "Department", width: "14%", render: (r) => <Text bold>{r.name}</Text> },
  { label: "Directory groups", width: "20%", render: (r) => <Box sx={{ fontSize: 13 }}>{list(r.groups)}</Box> },
  { label: "Members", width: "8%", align: "right", render: (r) => n(r.members) },
  { label: "Department admin", width: "13%", render: (r) => r.admin },
  { label: "Assistants", width: "20%", render: (r) => <Text muted>{list(r.assistants)}</Text> },
  { label: "Connectors", width: "16%", render: (r) => <Text muted>{list(r.connectors)}</Text> },
  { label: "Monthly budget", width: "9%", align: "right", render: (r) => r.budget },
];

/** Side panel: the groups a department is made of, and what its members get. */
function DepartmentPanel({ dept, view, onClose }: { dept: DepartmentRow; view: DepartmentsView; onClose: () => void }) {
  const [groups, setGroups] = useState(dept.groups);
  const save = useApiSend(api.updateDepartment);
  const toggle = (g: string) => { setGroups((cur) => (cur.includes(g) ? cur.filter((x) => x !== g) : [...cur, g])); };
  const members = view.groups.filter((g) => groups.includes(g.name)).reduce((s, g) => s + g.members, 0);
  return (
    <SidePanel
      open
      onClose={onClose}
      title={dept.name}
      sub={`${n(members)} members · admin ${dept.admin}`}
      icon={<IconBox icon="grid" />}
      footer={
        <>
          <Button onClick={onClose}>Close</Button>
          <Button
            variant="contained"
            loading={save.pending}
            onClick={() => { save.send({ groups }, { params: { departmentId: dept.id }, done: () => "Department saved · recorded in audit log", then: onClose }); }}
          >
            Save
          </Button>
        </>
      }
    >
      <Box>
        <Label>Directory groups</Label>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mt: 1 }}>
          {view.groups.filter((g) => g.name !== "Auditors").map((g) => (
            <ToggleChip key={g.name} on={groups.includes(g.name)} onClick={() => { toggle(g.name); }}>{g.name}</ToggleChip>
          ))}
        </Box>
        <Box sx={{ mt: 1 }}>
          <Hint>Members of these groups see {dept.name} in the chat app’s department switcher. A group belongs to one department; picking it here moves it.</Hint>
        </Box>
      </Box>
      <Box>
        <Label>Assistants its members can use</Label>
        {dept.assistants.length ? <Box sx={{ mt: 0.5 }}>{dept.assistants.map((a) => <Box key={a} sx={{ fontSize: 13, py: 0.5 }}>{a}</Box>)}</Box> : <Text muted>None yet</Text>}
      </Box>
      <Box>
        <Label>Connectors allowed</Label>
        <Box sx={{ mt: 1 }}>{dept.connectors.length ? <Tags items={dept.connectors} /> : <Text muted>None yet</Text>}</Box>
      </Box>
      <KeyValues
        items={[
          { label: "Department admin", value: dept.admin },
          { label: "Monthly budget", value: dept.budget },
          { label: "Use counted against", value: `${dept.name} cost centre` },
        ]}
      />
    </SidePanel>
  );
}

function NewDepartment({ view, onClose }: { view: DepartmentsView; onClose: () => void }) {
  const [name, setName] = useState("");
  const [group, setGroup] = useState(view.groups[0]?.name ?? "");
  const [admin, setAdmin] = useState("");
  const create = useApiSend(api.createDepartment);
  return (
    <Modal
      open
      onClose={onClose}
      title="New department"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="contained"
            loading={create.pending}
            onClick={() => { create.send({ name, group, admin }, { done: (r) => `${r.name} created`, then: onClose }); }}
          >
            Create
          </Button>
        </>
      }
    >
      <TextField label="Name" placeholder="e.g. Planning" value={name} onChange={(e) => { setName(e.target.value); }} autoFocus />
      <TextField select label="Directory group" value={group} onChange={(e) => { setGroup(e.target.value); }} helperText="A group belongs to one department. Choosing one here moves it.">
        {view.groups.map((g) => <MenuItem key={g.name} value={g.name}>{g.name}</MenuItem>)}
      </TextField>
      <TextField label="Department admin" placeholder="Name or email" value={admin} onChange={(e) => { setAdmin(e.target.value); }} />
      <Hint>The new department appears in every department list: chat app, assistants, knowledge, agents, users and budgets.</Hint>
    </Modal>
  );
}

export default function AccessDepartmentsPage() {
  const q = useApiQuery(api.listDepartments);
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const view = q.data;
  const dept = view?.items.find((d) => d.id === open);
  const mapped = view ? view.groups.length - view.unmappedGroups.length : 0;
  const unmapped = view?.unmappedGroups ?? [];
  return (
    <Section>
      <PageHeader
        title="Departments"
        subtitle="The same department list is used everywhere: the chat app’s department switcher, assistants, knowledge, agents, users and budgets. Each department is made from directory groups and decides which assistants, knowledge and connectors its members see, and whose budget their use counts against."
        actions={
          <>
            {chatUrl ? (
              <Button href={chatUrl} target="_blank" rel="noopener" startIcon={<Icon name="ext" fontSize="small" />}>See it in the chat app</Button>
            ) : null}
            <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }} disabled={!view}>New department</Button>
          </>
        }
      />
      {view ? (
        <StatGrid
          stats={[
            { label: "Departments", value: String(view.total), tone: "pri", icon: "grid" },
            { label: "People covered", value: n(view.peopleCovered), tone: "sec", icon: "users" },
            { label: "Groups in a department", value: `${String(mapped)} of ${String(view.groups.length)}`, tone: "ok", icon: "layers" },
            { label: "Groups that see every department", value: String(unmapped.length), tone: "warn", icon: "eye" },
          ]}
        />
      ) : null}
      <DataTable
        query={q}
        columns={columns}
        onRowClick={(r) => { setOpen(r.id); }}
        rowLabel={(r) => `Open ${r.name}`}
      />
      {view ? (
        <Callout>
          {unmapped.length ? <><b>{unmapped.join(" and ")}</b> {unmapped.length === 1 ? "is" : "are"} not tied to one department: {unmapped.length === 1 ? "its" : "their"} members can open every department read-only.</> : "Every group is in a department."}{" "}
          A person in several groups sees each matching department in the chat app’s switcher.
        </Callout>
      ) : null}
      {view && dept ? <DepartmentPanel key={dept.id} dept={dept} view={view} onClose={() => { setOpen(null); }} /> : null}
      {view && creating ? <NewDepartment view={view} onClose={() => { setCreating(false); }} /> : null}
    </Section>
  );
}
