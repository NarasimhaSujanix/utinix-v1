// Users & access › Admin roles (/access/roles).
// The permissions each admin role carries, who holds which role in which scope, and assigning
// or removing a role. Data: access.getRoles, access.assignRole, access.removeRole.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { Link as RouterLink } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { RoleAssignment, RolesView } from "../../api/types/access";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, Icon, Loadable, Modal, PageHeader, PersonAvatar, RowTable, Section, Text } from "../../components";

const th = { bgcolor: "action.hover", fontWeight: 600, fontSize: 13, color: "text.secondary", p: "11px 14px", borderBottom: 1, borderColor: "divider" } as const;
const td = { p: "11px 14px", borderBottom: 1, borderColor: "divider" } as const;

function RolesMatrix({ view }: { view: RolesView }) {
  return (
    <Box sx={{ overflowX: "auto", border: 1, borderColor: "divider", borderRadius: "12px" }}>
      <Box component="table" sx={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
        <thead>
          <tr>
            <Box component="th" scope="col" sx={{ ...th, width: "22%", textAlign: "left" }}>Role</Box>
            <Box component="th" scope="col" sx={{ ...th, width: "8%", textAlign: "right" }}>People</Box>
            {view.permissions.map((p) => <Box component="th" key={p} scope="col" sx={{ ...th, width: "10%", textAlign: "right", whiteSpace: "normal" }}>{p}</Box>)}
          </tr>
        </thead>
        <tbody>
          {view.roles.map((r) => (
            <tr key={r.name}>
              <Box component="th" scope="row" sx={{ ...td, textAlign: "left" }}>
                <b>{r.name}</b>
                <Box component="span" sx={{ display: "block", fontWeight: 400, fontSize: 12, color: "text.secondary" }}>{r.description}</Box>
              </Box>
              <Box component="td" sx={{ ...td, textAlign: "right" }}>{r.people.toLocaleString("en-IN")}</Box>
              {r.grants.map((g, i) => (
                <Box component="td" key={view.permissions[i] ?? i} sx={{ ...td, textAlign: "right" }}>
                  {g ? <Box component="span" sx={{ color: "success.main", display: "inline-flex" }} aria-label="Yes"><Icon name="check" fontSize="small" /></Box> : <Box component="span" sx={{ color: "text.disabled" }} aria-label="No">—</Box>}
                </Box>
              ))}
            </tr>
          ))}
        </tbody>
      </Box>
    </Box>
  );
}

export function AssignRole({ view, userId, onClose }: { view: RolesView; userId?: string; onClose: () => void }) {
  const roles = view.roles.filter((r) => r.name !== "Member");
  const [person, setPerson] = useState(userId ?? view.people[0]?.id ?? "");
  const [role, setRole] = useState(roles[0]?.name ?? "");
  const [scope, setScope] = useState(view.scopes[0] ?? "");
  const [expires, setExpires] = useState(true);
  const save = useApiSend(api.assignRole);
  return (
    <Modal
      open
      onClose={onClose}
      title="Assign an admin role"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" loading={save.pending} onClick={() => { save.send({ userId: person, role, scope, expires }, { done: (r) => `${r.name} is now ${r.role} · ${r.scope} · recorded in audit log`, then: onClose }); }}>Assign</Button>
        </>
      }
    >
      <TextField select label="Person" value={person} onChange={(e) => { setPerson(e.target.value); }}>
        {view.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}
      </TextField>
      <TextField select label="Role" value={role} onChange={(e) => { setRole(e.target.value); }}>
        {roles.map((r) => <MenuItem key={r.name} value={r.name}>{r.name}</MenuItem>)}
      </TextField>
      <TextField select label="Scope" value={scope} onChange={(e) => { setScope(e.target.value); }} helperText="A department scope covers all of its groups. An assistant scope covers that assistant only.">
        {view.scopes.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}
      </TextField>
      <FormControlLabel control={<Checkbox size="small" checked={expires} onChange={(e) => { setExpires(e.target.checked); }} />} label="Expires after 90 days unless renewed" sx={{ "& .MuiFormControlLabel-label": { fontSize: 14 } }} />
    </Modal>
  );
}

export default function AccessRolesPage() {
  const q = useApiQuery(api.getRoles);
  const [assigning, setAssigning] = useState(false);
  const [removing, setRemoving] = useState<RoleAssignment | null>(null);
  const remove = useApiSend(api.removeRole);

  const columns: Column<RoleAssignment>[] = [
    { label: "Person", width: "26%", render: (r) => <Link component={RouterLink} to={`/user/${r.userId}`} underline="hover" color="inherit" sx={{ display: "inline-flex", alignItems: "center", gap: 1, fontSize: 14 }}><PersonAvatar name={r.name} size={24} />{r.name}</Link> },
    { label: "Role", width: "18%", render: (r) => r.role },
    { label: "Scope", width: "28%", render: (r) => <Text>{r.scope}</Text> },
    { label: "Expires", width: "12%", render: (r) => <Text>{r.expires}</Text> },
    { label: "", width: "16%", align: "right", render: (r) => <Button size="small" onClick={() => { setRemoving(r); }}>Remove</Button> },
  ];

  return (
    <Section>
      <PageHeader
        title="Admin roles"
        subtitle="Separate roles for platform admins, assistant owners and auditors, each limited to a scope. Nobody needs full admin to do their job."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAssigning(true); }} disabled={!q.data}>Assign a role</Button>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <RolesMatrix view={v} />
            <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600 }}>Who has a role</Typography>
            <RowTable rows={v.assignments} columns={columns} empty="No admin roles assigned." />
            <Callout>People counts are for the whole organisation; the list shows the sample users. Roles expire after 90 days unless renewed, admins sign in with a security key, and admin actions are recorded in the audit log.</Callout>
            {assigning ? <AssignRole view={v} onClose={() => { setAssigning(false); }} /> : null}
          </>
        )}
      </Loadable>
      <ConfirmDialog
        open={removing !== null}
        title="Remove this role?"
        text={removing ? `${removing.name} loses ${removing.role} (${removing.scope}) at once.` : ""}
        confirm="Remove"
        pending={remove.pending}
        onClose={() => { setRemoving(null); }}
        onConfirm={() => { if (removing) remove.send(undefined, { params: { assignmentId: removing.id }, done: (r) => r.message, then: () => { setRemoving(null); } }); }}
      />
    </Section>
  );
}
