// Users & access › Feature permissions (/access/features).
// What each directory group can do, arranged by department. Permissions add up: a person gets
// everything the all-staff default and any of their groups allow. Ticks are kept until Save.
// Data: access.getFeaturePermissions, access.updateFeaturePermissions, access.getEffectiveAccess.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import { Link as RouterLink, useSearchParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AccessGrant, FeaturePermissionsView, GroupColumn, PermissionChange, PermissionRow } from "../../api/types/access";
import { Callout, FilterField, Icon, Label, LinkButton, Loadable, Modal, PageHeader, Section, Text } from "../../components";
import { GroupPanel } from "./GroupPanel";

const ALL = "All departments";
type Kind = PermissionChange["kind"];
type Pending = Map<string, PermissionChange>;
const key = (c: Pick<PermissionChange, "kind" | "name" | "group">) => `${c.kind}|${c.name}|${c.group ?? "*"}`;

function byDept(groups: GroupColumn[]): [string, GroupColumn[]][] {
  const out: [string, GroupColumn[]][] = [];
  for (const g of groups) {
    const last = out[out.length - 1];
    if (last && last[0] === g.department) last[1].push(g);
    else out.push([g.department, [g]]);
  }
  return out;
}

const cellSx = { textAlign: "center", p: 1, borderBottom: 1, borderColor: "divider" } as const;
const dl = { borderLeft: 1, borderColor: "divider" } as const;

function Matrix({ kind, label, rows, groups, pending, onToggle, onGroup }: {
  kind: Kind;
  label: string;
  rows: PermissionRow[];
  groups: GroupColumn[];
  pending: Pending;
  onToggle: (c: PermissionChange) => void;
  onGroup: (id: string) => void;
}) {
  const depts = byDept(groups);
  const val = (name: string, group: string | null, saved: boolean) => pending.get(key({ kind, name, group }))?.on ?? saved;
  return (
    <Box sx={{ overflowX: "auto", border: 1, borderColor: "divider", borderRadius: "12px" }}>
      <Box component="table" sx={{ width: "100%", borderCollapse: "separate", borderSpacing: 0, fontSize: 14, "& thead th": { bgcolor: "action.hover", fontWeight: 600, fontSize: 13, color: "text.secondary", p: "11px 14px", borderBottom: 1, borderColor: "divider" } }}>
        <thead>
          <tr>
            <Box component="th" scope="col" rowSpan={2} sx={{ position: "sticky", left: 0, zIndex: 2, minWidth: 220, textAlign: "left" }}>{label}</Box>
            <Box component="th" scope="col" rowSpan={2} sx={{ minWidth: 104, textAlign: "center", fontWeight: 500 }}>All staff<Box component="span" sx={{ display: "block", fontSize: 12 }}>default</Box></Box>
            {depts.map(([d, gs]) => <Box component="th" key={d} scope="colgroup" colSpan={gs.length} sx={{ ...dl, textAlign: "center", fontSize: 12 }}>{d}</Box>)}
          </tr>
          <tr>
            {depts.map(([, gs]) => gs.map((g, k) => (
              <Box component="th" key={g.id} scope="col" sx={{ ...(k === 0 ? dl : {}), minWidth: 92, maxWidth: 120, whiteSpace: "normal", textAlign: "center", fontWeight: 500, fontSize: 12, lineHeight: 1.25 }}>
                <LinkButton onClick={() => { onGroup(g.id); }}>{g.name}</LinkButton>
                <Box component="span" sx={{ display: "block", color: "text.disabled" }}>{g.members.toLocaleString("en-IN")}</Box>
              </Box>
            )))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const def = val(r.name, null, r.allStaff);
            return (
              <tr key={r.name}>
                <Box component="th" scope="row" sx={{ position: "sticky", left: 0, zIndex: 1, bgcolor: "background.paper", textAlign: "left", fontWeight: 500, p: "11px 14px", borderBottom: 1, borderColor: "divider", boxShadow: (t) => `1px 0 0 ${t.palette.divider}` }}>{r.name}</Box>
                <Box component="td" sx={cellSx}>
                  <Checkbox size="small" checked={def} onChange={(e) => { onToggle({ kind, name: r.name, group: null, on: e.target.checked }); }} slotProps={{ input: { "aria-label": `${r.name} for all staff` } }} />
                </Box>
                {depts.map(([, gs]) => gs.map((g, k) => (
                  <Box component="td" key={g.id} sx={{ ...cellSx, ...(k === 0 ? dl : {}) }}>
                    {def ? (
                      <Checkbox size="small" checked disabled title="On for all staff" slotProps={{ input: { "aria-label": `${r.name} for ${g.name}: on for all staff` } }} />
                    ) : (
                      <Checkbox size="small" checked={val(r.name, g.name, r.groups[g.name] ?? false)} onChange={(e) => { onToggle({ kind, name: r.name, group: g.name, on: e.target.checked }); }} slotProps={{ input: { "aria-label": `${r.name} for ${g.name}` } }} />
                    )}
                  </Box>
                )))}
              </tr>
            );
          })}
        </tbody>
      </Box>
    </Box>
  );
}

function GrantLine({ g }: { g: AccessGrant }) {
  return (
    <Box title={g.via.join(", ")} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
      <Box component="span" sx={{ color: g.on ? "success.main" : "text.disabled", display: "flex" }}><Icon name={g.on ? "check" : "x"} fontSize="small" /></Box>
      <Box sx={{ flex: 1 }}>{g.name}</Box>
      {g.on ? <Text muted>{g.via[0]}{g.via.length > 1 ? ` +${String(g.via.length - 1)}` : ""}</Text> : null}
    </Box>
  );
}

function PreviewAccess({ view, onClose }: { view: FeaturePermissionsView; onClose: () => void }) {
  const [userId, setUserId] = useState(view.people[0]?.id ?? "");
  const q = useApiQuery(api.getEffectiveAccess, { userId });
  return (
    <Modal open wide onClose={onClose} title="Preview a person’s access">
      <TextField select label="Person" value={userId} onChange={(e) => { setUserId(e.target.value); }}>
        {view.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}
      </TextField>
      <Loadable query={q}>
        {(e) => (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
            <Text muted>Groups: {e.groups.join(", ") || "none"} · Template: {e.templates.join(", ") || "—"}</Text>
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}><Label>Features</Label>{e.features.map((g) => <GrantLine key={g.name} g={g} />)}</Box>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
                <Label>Models</Label>
                {e.models.map((g) => <GrantLine key={g.name} g={g} />)}
                <Box sx={{ mt: 1.25 }}><Label>Assistants ({e.assistants.length})</Label></Box>
                {e.assistants.length ? e.assistants.map((a) => <GrantLine key={a.id} g={{ name: a.name, on: true, via: a.via }} />) : <Text muted>None</Text>}
              </Box>
            </Box>
            <Button size="small" component={RouterLink} to={`/user/${userId}/access`} sx={{ alignSelf: "flex-start" }}>Open full effective access</Button>
          </Box>
        )}
      </Loadable>
    </Modal>
  );
}

export default function AccessFeaturesPage() {
  const q = useApiQuery(api.getFeaturePermissions);
  const [params, setParams] = useSearchParams();
  const dept = params.get("department") ?? ALL;
  const [filter, setFilter] = useState("");
  const [pending, setPending] = useState<Pending>(new Map());
  const [group, setGroup] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);
  const save = useApiSend(api.updateFeaturePermissions);

  const view = q.data;
  const cols = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return (view?.groups ?? []).filter((g) => (dept === ALL || g.department === dept) && (!f || `${g.name} ${g.department}`.toLowerCase().includes(f)));
  }, [view, dept, filter]);
  const depts = [ALL, ...new Set((view?.groups ?? []).map((g) => g.department))];
  const nDepts = new Set(cols.map((g) => g.department)).size;

  const toggle = (c: PermissionChange) => { setPending((cur) => new Map(cur).set(key(c), c)); };
  const submit = () => {
    const changes = [...pending.values()];
    if (!changes.length) { save.send({ changes }, { done: () => "No changes to save" }); return; }
    save.send({ changes }, { done: () => `${String(changes.length)} permission change${changes.length === 1 ? "" : "s"} saved · recorded in audit log`, then: () => { setPending(new Map()); } });
  };

  return (
    <Section>
      <PageHeader
        title="Feature permissions"
        subtitle="What each directory group can do. Permissions add up: a person gets everything the default and any of their groups allow. A tick in “All staff” turns a feature on for everyone."
        actions={
          <>
            <Button startIcon={<Icon name="eye" fontSize="small" />} onClick={() => { setPreview(true); }} disabled={!view}>Preview a person’s access</Button>
            <Button variant="contained" loading={save.pending} onClick={submit}>Save</Button>
          </>
        }
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5 }}>
              <TextField select size="small" value={dept} onChange={(e) => { setParams(e.target.value === ALL ? {} : { department: e.target.value }); }} slotProps={{ htmlInput: { "aria-label": "Department" } }} sx={{ minWidth: 200 }}>
                {depts.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}
              </TextField>
              <FilterField value={filter} onChange={setFilter} placeholder="Filter groups" />
              <Typography sx={{ fontSize: 12, color: "text.secondary" }}>
                {cols.length} of {v.groups.length} groups · {nDepts} department{nDepts === 1 ? "" : "s"}
                {pending.size ? <Box component="b" sx={{ color: "warning.main" }}> · {pending.size} unsaved change{pending.size === 1 ? "" : "s"}</Box> : null}
              </Typography>
            </Box>
            {cols.length ? (
              <>
                <Matrix kind="feature" label="Feature" rows={v.features} groups={cols} pending={pending} onToggle={toggle} onGroup={setGroup} />
                <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600 }}>Model access</Typography>
                <Matrix kind="model" label="Model" rows={v.models} groups={cols} pending={pending} onToggle={toggle} onGroup={setGroup} />
              </>
            ) : (
              <Box sx={{ py: 6, textAlign: "center", color: "text.secondary", bgcolor: "action.hover", borderRadius: "14px" }}>No group matches.</Box>
            )}
            <Callout>
              Groups come from your directory and are arranged by <Link component={RouterLink} to="/access/departments">department</Link>. Assistants a group can use are set in each assistant’s Rollout tab or on the{" "}
              <Link component={RouterLink} to="/access/groups">Groups</Link> page. Assistants staff build stay private until a moderator approves publishing, and write actions always need the person’s own approval, whatever their group.
            </Callout>
            {preview ? <PreviewAccess view={v} onClose={() => { setPreview(false); }} /> : null}
          </>
        )}
      </Loadable>
      {group ? <GroupPanel groupId={group} onClose={() => { setGroup(null); }} /> : null}
    </Section>
  );
}
