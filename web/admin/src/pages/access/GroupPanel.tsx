// The group side panel, opened from Groups, Feature permissions, Document permissions and
// Access templates: members, the assistants and collections the group can use, its features
// and access template. Local groups also edit their members here and can be deleted.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { GroupDetail } from "../../api/types/access";
import {
  Callout,
  CheckRow,
  ConfirmDialog,
  FilterField,
  Hint,
  Icon,
  IconBox,
  Label,
  Modal,
  PersonAvatar,
  SidePanel,
  StatusChip,
  Text,
} from "../../components";
import { GroupConnectors } from "./PeopleConnectors";

const n = (v: number) => v.toLocaleString("en-IN");

function MembersEditor({ g, onClose }: { g: GroupDetail; onClose: () => void }) {
  const [members, setMembers] = useState(() => new Set(g.everyone.filter((p) => p.member).map((p) => p.id)));
  const save = useApiSend(api.setGroupMembers);
  return (
    <Modal
      open
      onClose={onClose}
      title={`Members of ${g.group}`}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="contained"
            loading={save.pending}
            onClick={() => {
              save.send({ members: [...members] }, { params: { groupId: g.id }, done: (r) => `${r.group}: ${String(r.members)} member${r.members === 1 ? "" : "s"} · recorded in audit log`, then: onClose });
            }}
          >
            Save members
          </Button>
        </>
      }
    >
      <Box sx={{ maxHeight: "50vh", overflow: "auto" }}>
        {g.everyone.map((p) => (
          <CheckRow
            key={p.id}
            checked={members.has(p.id)}
            onChange={(on) => { setMembers((cur) => { const next = new Set(cur); if (on) next.add(p.id); else next.delete(p.id); return next; }); }}
          >
            <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><PersonAvatar name={p.name} size={22} />{p.name} <Text muted>{p.department}</Text></Box>
          </CheckRow>
        ))}
      </Box>
    </Modal>
  );
}

function GroupForm({ g, onClose }: { g: GroupDetail; onClose: () => void }) {
  const navigate = useNavigate();
  const [assistants, setAssistants] = useState(() => new Set(g.assistantChoices.filter((a) => a.on).map((a) => a.id)));
  const [collections, setCollections] = useState(() => new Set(g.collections.filter((c) => c.on && !c.allStaff).map((c) => c.name)));
  const [template, setTemplate] = useState(g.template);
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const save = useApiSend(api.updateGroup);
  const del = useApiSend(api.deleteGroup);
  const toggle = (set: Set<string>, id: string, on: boolean) => { const next = new Set(set); if (on) next.add(id); else next.delete(id); return next; };

  const submit = () => {
    const before = new Set(g.assistantChoices.filter((a) => a.on).map((a) => a.id));
    const added = [...assistants].filter((x) => !before.has(x)).length;
    const removed = [...before].filter((x) => !assistants.has(x)).length;
    const colBefore = new Set(g.collections.filter((c) => c.on && !c.allStaff).map((c) => c.name));
    const colChanges = [...collections].filter((x) => !colBefore.has(x)).length + [...colBefore].filter((x) => !collections.has(x)).length;
    const parts = [
      ...(added || removed ? [`${String(added)} assistant${added === 1 ? "" : "s"} added, ${String(removed)} removed`] : []),
      ...(colChanges ? [`${String(colChanges)} collection change${colChanges === 1 ? "" : "s"}`] : []),
      ...(template !== g.template ? [`template ${template}`] : []),
    ];
    if (!parts.length) { onClose(); return; }
    save.send(
      { assistants: [...assistants], collections: [...collections], template },
      { params: { groupId: g.id }, done: () => `${g.group}: ${parts.join(" · ")} · recorded in audit log`, then: onClose },
    );
  };

  const q = filter.trim().toLowerCase();
  const shown = g.assistantChoices.filter((a) => !q || `${a.name} ${a.department}`.toLowerCase().includes(q));
  return (
    <SidePanel
      open
      onClose={onClose}
      title={g.group}
      sub={`${n(g.members)} members · from ${g.source} · ${g.departmentLabel}`}
      icon={<IconBox icon="users" />}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={save.pending} onClick={submit}>Save</Button></>}
    >
      {g.local ? (
        <>
          <Callout>Local group: members are managed here, not in the directory.{g.ends ? ` Ends ${g.ends}.` : ""}</Callout>
          <Box sx={{ display: "flex", gap: 1 }}>
            <Button size="small" startIcon={<Icon name="users" fontSize="small" />} onClick={() => { setEditing(true); }}>Edit members</Button>
            <Button size="small" variant="contained" color="error" startIcon={<Icon name="trash" fontSize="small" />} onClick={() => { setDeleting(true); }}>Delete group</Button>
          </Box>
        </>
      ) : null}
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>Members</Label>
        {g.people.map((p) => (
          <Link key={p.id} component={RouterLink} to={`/user/${p.id}`} underline="none" color="text.primary" sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
            <PersonAvatar name={p.name} size={24} />
            <Box sx={{ flex: 1 }}>{p.name} <Text muted>{p.office}</Text></Box>
            <Icon name="right" fontSize="small" />
          </Link>
        ))}
        <Hint>
          {g.people.length ? `and ${n(Math.max(0, g.members - g.people.length))} more` : `${n(g.members)} people`} from {g.source}. {g.local ? "Membership is managed here." : "Membership is managed in the directory."}
        </Hint>
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
        <Label>Assistants this group can use ({String(assistants.size)} of {String(g.assistantChoices.length)})</Label>
        <FilterField value={filter} onChange={setFilter} placeholder="Filter assistants" />
        <Box>
          {shown.map((a) => (
            <CheckRow
              key={a.id}
              checked={assistants.has(a.id)}
              disabled={a.status === "Not started"}
              onChange={(on) => { setAssistants((cur) => toggle(cur, a.id, on)); }}
              aside={<StatusChip label={a.status} />}
            >
              {a.name} <Text muted>{a.department}</Text>
            </CheckRow>
          ))}
        </Box>
        <Hint>Not-started assistants can’t be opened to groups yet.</Hint>
      </Box>
      <Box>
        <Label>Collections this group can search</Label>
        {g.collections.map((c) => (
          <CheckRow
            key={c.name}
            checked={c.allStaff || collections.has(c.name)}
            disabled={c.allStaff}
            onChange={(on) => { setCollections((cur) => toggle(cur, c.name, on)); }}
            aside={c.allStaff ? <Text muted>All staff</Text> : c.confidential ? <StatusChip label="Confidential" tone="warn" /> : null}
          >
            {c.name}
          </CheckRow>
        ))}
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75, alignItems: "flex-start" }}>
        <Label>Features</Label>
        <Box sx={{ fontSize: 13 }}>
          {g.features.on} of {g.features.total} features{g.features.added.length ? ` · adds ${g.features.added.join(", ")}` : " · only the all-staff defaults"}
        </Box>
        <Button size="small" startIcon={<Icon name="sliders" fontSize="small" />} onClick={() => { void navigate(`/access/features?department=${encodeURIComponent(g.departmentLabel)}`); }}>
          Edit in feature permissions
        </Button>
      </Box>
      <TextField select label="Access template" value={template} onChange={(e) => { setTemplate(e.target.value); }} helperText="How far up and across the organisation members can see.">
        {g.templates.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
      </TextField>
      <GroupConnectors group={g.group} />
      {editing ? <MembersEditor g={g} onClose={() => { setEditing(false); onClose(); }} /> : null}
      <ConfirmDialog
        open={deleting}
        title={`Delete ${g.group}?`}
        text="Members lose anything they had only through this group. Directory groups are not affected."
        confirm="Delete group"
        pending={del.pending}
        onClose={() => { setDeleting(false); }}
        onConfirm={() => { del.send(undefined, { params: { groupId: g.id }, done: (r) => r.message, then: () => { setDeleting(false); onClose(); } }); }}
      />
    </SidePanel>
  );
}

/** Opens the panel for one group (by its id); closes with onClose. */
export function GroupPanel({ groupId, onClose }: { groupId: string; onClose: () => void }) {
  const q = useApiQuery(api.getGroup, { groupId });
  if (!q.data) return null;
  return <GroupForm key={groupId} g={q.data} onClose={onClose} />;
}
