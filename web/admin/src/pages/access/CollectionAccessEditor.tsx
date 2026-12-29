// Who can find a collection: one setting, shown both in Users & access › Document permissions and on
// the collection's Access tab (prototype p19). Mirror the source's permissions, then all staff, groups
// or (confidential only) named people, and whether people can search it in their own chats.
// Data: access.updateCollectionAccess.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState, type ReactNode } from "react";
import * as api from "../../api/endpoints/access";
import { useApiSend } from "../../api/hooks";
import type { CollectionAccess, DocumentPermissionsView } from "../../api/types/access";
import { CheckRow, FilterField, Label, StatusChip, Text } from "../../components";

const CONF = "Confidential files";
type GroupRow = DocumentPermissionsView["groups"][number];

const Opt = ({ title, note, badge }: { title: string; note: string; badge?: string | undefined }) => (
  <Box><b style={{ fontSize: 13 }}>{title}</b>{badge ? <> <StatusChip label={badge} tone="ok" /></> : null}<Box sx={{ fontSize: 12, color: "text.secondary" }}>{note}</Box></Box>
);

export function CollectionAccessEditor({ c, view, onSaved, extra }: { c: CollectionAccess; view: DocumentPermissionsView; onSaved?: () => void; extra?: ReactNode }) {
  const [tpl, setTpl] = useState(c.template);
  const [all, setAll] = useState(c.allStaff);
  const [groups, setGroups] = useState(() => new Set(c.groups));
  const [named, setNamed] = useState(c.named);
  const [mirror, setMirror] = useState(c.mirror);
  const [own, setOwn] = useState(c.ownChats);
  const [pick, setPick] = useState(view.people[0]?.id ?? "");
  const [filter, setFilter] = useState("");
  const save = useApiSend(api.updateCollectionAccess);
  const conf = tpl === CONF;
  const f = filter.trim().toLowerCase();
  const byDept = new Map<string, GroupRow[]>();
  for (const g of view.groups) byDept.set(g.department, [...(byDept.get(g.department) ?? []), g]);
  const name = (id: string) => view.people.find((p) => p.id === id)?.name ?? id;

  const submit = () => {
    const gs = [...groups];
    const keepNamed = conf ? named : [];
    const allStaff = !conf && all;
    const summary = allStaff ? "all staff" : `${String(gs.length)} group${gs.length === 1 ? "" : "s"}${keepNamed.length ? ` + ${String(keepNamed.length)} named` : ""}`;
    save.send(
      { template: tpl, allStaff, groups: gs, named: keepNamed, mirror: c.canMirror && mirror, ownChats: !conf && own },
      { params: { collectionId: c.id }, done: () => `${c.name}: ${summary}${c.canMirror && mirror ? " · source permissions mirrored" : ""} · recorded in audit log`, ...(onSaved ? { then: onSaved } : {}) },
    );
  };

  return (
    <>
      <FormControlLabel
        sx={{ alignItems: "flex-start", m: 0, opacity: c.canMirror ? 1 : 0.6 }}
        control={<Checkbox size="small" checked={c.canMirror && mirror} disabled={!c.canMirror} onChange={(e) => { setMirror(e.target.checked); }} sx={{ pt: 0.25 }} />}
        label={<Opt title="Mirror the source’s permissions" badge={c.canMirror ? "Recommended" : undefined} note={c.canMirror ? "A person finds a passage only if they could open the original file at the source, and is also allowed below. Checked again every 15 minutes." : "Uploads and websites have no permissions to copy, so the groups below decide."} />}
      />
      <TextField select label="Access template" value={tpl} onChange={(e) => { setTpl(e.target.value); if (e.target.value === CONF) { setAll(false); setOwn(false); } }}>
        {view.templates.map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
      </TextField>
      <FormControlLabel control={<Checkbox size="small" checked={all} disabled={conf} onChange={(e) => { setAll(e.target.checked); }} />} label="All staff can find it" sx={{ "& .MuiFormControlLabel-label": { fontSize: 13 } }} />
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>Groups</Label>
        <FilterField value={filter} onChange={setFilter} placeholder="Filter groups or departments" />
        <Box sx={{ display: "flex", flexDirection: "column", gap: 1, maxHeight: 280, overflowY: "auto" }}>
          {[...byDept].map(([d, gs]) => {
            const shown = gs.filter((g) => !f || `${g.name} ${d}`.toLowerCase().includes(f));
            return shown.length ? (
              <Box key={d}>
                <Label>{d}</Label>
                {shown.map((g) => (
                  <CheckRow key={g.id} checked={groups.has(g.name)} onChange={(on) => { setGroups((cur) => { const s = new Set(cur); if (on) s.add(g.name); else s.delete(g.name); return s; }); }}>
                    {g.name} <Box component="span" sx={{ color: "text.disabled" }}>({g.members.toLocaleString("en-IN")})</Box>
                  </CheckRow>
                ))}
              </Box>
            ) : null;
          })}
        </Box>
      </Box>
      {conf ? (
        <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
          <Label>Named people</Label>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
            {named.length ? named.map((id) => <Chip key={id} size="small" label={name(id)} onDelete={() => { setNamed((cur) => cur.filter((x) => x !== id)); }} aria-label={`${name(id)}, press Delete to remove`} />) : <Text muted>Nobody named.</Text>}
          </Box>
          <Box sx={{ display: "flex", gap: 1 }}>
            <TextField select size="small" value={pick} onChange={(e) => { setPick(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Person to add" } }} sx={{ flex: 1 }}>
              {view.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}
            </TextField>
            <Button size="small" onClick={() => { setNamed((cur) => (cur.includes(pick) ? cur : [...cur, pick])); }}>Add</Button>
          </Box>
          <Text muted>Confidential collections: only these people and the groups above, never all staff.</Text>
        </Box>
      ) : null}
      <FormControlLabel
        sx={{ alignItems: "flex-start", m: 0 }}
        control={<Checkbox size="small" checked={!conf && own} disabled={conf} onChange={(e) => { setOwn(e.target.checked); }} sx={{ pt: 0.25 }} />}
        label={<Opt title="People can search it in their own chats" note="Otherwise only assistants that use it search it. Never for confidential collections." />}
      />
      {extra}
      <Box><Button variant="contained" loading={save.pending} onClick={submit}>Save</Button></Box>
    </>
  );
}
