// Users & access › Access templates (/access/templates).
// Ready-made rules for how far up and across the organisation people see. Cards open a side panel
// (rules, YAML, groups, collections, local accounts); the editor creates, edits, duplicates and
// deletes templates and moves groups onto them.
// Data: access.listTemplates, access.createTemplate, access.saveTemplate, access.deleteTemplate.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useMemo, useState } from "react";
import { Link as RouterLink } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { TemplateDefinition, TemplateRow, TemplatesView } from "../../api/types/access";
import {
  CodeBlock,
  FilterField,
  Hint,
  Icon,
  IconBox,
  KeyValues,
  Label,
  Loadable,
  Modal,
  PageHeader,
  PersonAvatar,
  Section,
  SidePanel,
  StatusChip,
  Text,
} from "../../components";
import { GroupPanel } from "./GroupPanel";

const n = (v: number) => v.toLocaleString("en-IN");
const plural = (k: number, w: string) => `${String(k)} ${w}${k === 1 ? "" : "s"}`;
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** One plain sentence for a template's rules (as the prototype's tplSentence). */
function sentence(x: TemplateDefinition): string {
  const across = x.across === "Chosen departments" ? (x.depts.length ? x.depts.join(", ") : "no department yet") : x.across.toLowerCase();
  const up = x.up === "Whole organisation" ? "whole organisation" : x.up.replace("Own ", "own ");
  return `Sees records of their ${up}, from ${across}. Confidential files: ${x.conf.toLowerCase()}. Uses ${x.ch.join(", ") || "no app"}. Agents: ${x.agents.toLowerCase()}.${x.share ? "" : " Can’t share chats outside their group."}${x.dl ? "" : " Downloads off."}`;
}

/** The template as policy YAML (as the prototype's tplYaml). */
function yaml(name: string, x: TemplateDefinition): string {
  const depts = x.across === "Chosen departments" ? `[${x.depts.map((d) => `"${d}"`).join(", ")}]` : `"${x.across}"`;
  const conf = x.conf === "Never" ? "deny" : x.conf === "Named people only" ? "named_only" : "own_department_min_grade_E5";
  return [
    `template: "${slug(name)}"`,
    "scope:",
    `  up_to: "${x.up}"`,
    `  match_on: "${x.match}"`,
    `  departments: ${depts}`,
    `confidential: ${conf}`,
    `channels: [${x.ch.map((c) => `"${c}"`).join(", ")}]`,
    `agents: "${x.agents}"`,
    `share_outside_group: ${String(x.share)}`,
    `downloads: ${String(x.dl)}`,
    `local_accounts_only: ${String(x.local)}`,
    "tools:",
    "  writes: approval_required   # always",
  ].join("\n");
}

const blank = (v: TemplatesView): TemplateDefinition => ({
  up: "Own office", across: v.options.across[1] ?? "", depts: [], conf: "Never", match: "Office", ch: [...v.options.channels], agents: v.options.agents[1] ?? "", share: true, dl: true, local: false,
});

function Pick({ id, label, value, options, onChange }: { id: string; label: string; value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <TextField select id={id} label={label} value={value} onChange={(e) => { onChange(e.target.value); }}>
      {options.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
    </TextField>
  );
}

function Tick({ label, checked, onChange }: { label: string; checked: boolean; onChange: (on: boolean) => void }) {
  return <FormControlLabel control={<Checkbox size="small" checked={checked} onChange={(e) => { onChange(e.target.checked); }} />} label={label} sx={{ mr: 2, "& .MuiFormControlLabel-label": { fontSize: 13 } }} />;
}

/** Create, edit or duplicate a template. `from` is copied; `editing` is changed in place. */
function TemplateEditor({ view, editing, from, onClose, onDelete }: { view: TemplatesView; editing: TemplateRow | null; from: TemplateRow | null; onClose: () => void; onDelete: (t: TemplateRow) => void }) {
  const src = editing ?? from;
  const [name, setName] = useState(editing ? editing.name : from ? `${from.name} (copy)` : "");
  const [desc, setDesc] = useState(src?.description ?? "");
  const [x, setX] = useState<TemplateDefinition>(() => structuredClone(src?.definition ?? blank(view)));
  const [groups, setGroups] = useState(() => new Set(editing ? editing.groups.map((g) => g.name) : []));
  const [filter, setFilter] = useState("");
  const create = useApiSend(api.createTemplate);
  const save = useApiSend(api.saveTemplate);
  const set = <K extends keyof TemplateDefinition>(k: K, v: TemplateDefinition[K]) => { setX((cur) => ({ ...cur, [k]: v })); };
  const toggle = <T,>(list: T[], v: T, on: boolean) => (on ? [...list, v] : list.filter((y) => y !== v));
  const f = filter.trim().toLowerCase();
  const rows = view.groupsByDepartment.filter((d) => !f || `${d.department} ${d.groups.map((g) => g.name).join(" ")}`.toLowerCase().includes(f));
  const title = editing ? `Edit ${editing.name}` : from ? `Duplicate ${from.name}` : "New access template";

  const submit = () => {
    const body = { name, description: desc, definition: x, groups: [...groups] };
    const verb = editing ? "saved" : "created";
    const before = new Set(editing?.groups.map((g) => g.name) ?? []);
    const moved = [...groups].filter((g) => !before.has(g)).length;
    const left = [...before].filter((g) => !groups.has(g)).length;
    const done = (r: TemplateRow) => `${r.name} ${verb}${moved ? ` · ${plural(moved, "group")} moved to it` : ""}${left ? ` · ${plural(left, "group")} moved off it` : ""} · recorded in audit log`;
    if (editing) save.send(body, { params: { templateId: editing.id }, done, then: onClose });
    else create.send(body, { done, then: onClose });
  };

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={title}
      footer={
        <>
          {editing ? <Button color="error" startIcon={<Icon name="trash" fontSize="small" />} onClick={() => { onDelete(editing); }}>Delete</Button> : null}
          <Box sx={{ flex: 1 }} />
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" loading={create.pending || save.pending} onClick={submit}>{editing ? "Save template" : "Create template"}</Button>
        </>
      }
    >
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label="Name" value={name} placeholder="e.g. Zonal office" onChange={(e) => { setName(e.target.value); }} />
        <TextField label="Short description" value={desc} placeholder="Who it is for, in one line" onChange={(e) => { setDesc(e.target.value); }} />
        <Pick id="te-up" label="How far up they can see" value={x.up} options={view.options.up} onChange={(v) => { set("up", v); }} />
        <Pick id="te-match" label="Matched on directory attribute" value={x.match} options={view.options.match} onChange={(v) => { set("match", v); }} />
      </Box>
      <Pick id="te-across" label="Which departments’ documents" value={x.across} options={view.options.across} onChange={(v) => { set("across", v); }} />
      {x.across === "Chosen departments" ? (
        <Box sx={{ display: "flex", flexWrap: "wrap" }}>
          {view.departments.map((d) => <Tick key={d} label={d} checked={x.depts.includes(d)} onChange={(on) => { set("depts", toggle(x.depts, d, on)); }} />)}
        </Box>
      ) : null}
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <Pick id="te-conf" label="Confidential files" value={x.conf} options={view.options.conf} onChange={(v) => { set("conf", v); }} />
        <Pick id="te-agents" label="Agents" value={x.agents} options={view.options.agents} onChange={(v) => { set("agents", v); }} />
      </Box>
      <Box>
        <Label>Apps they can use</Label>
        <Box>{view.options.channels.map((c) => <Tick key={c} label={c} checked={x.ch.includes(c)} onChange={(on) => { set("ch", toggle(x.ch, c, on)); }} />)}</Box>
      </Box>
      <Box sx={{ display: "flex", flexWrap: "wrap" }}>
        <Tick label="Can share chats outside their group" checked={x.share} onChange={(v) => { set("share", v); }} />
        <Tick label="Can download files and answers" checked={x.dl} onChange={(v) => { set("dl", v); }} />
        <Tick label="For local accounts only" checked={x.local} onChange={(v) => { set("local", v); }} />
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>Groups using this template</Label>
        <FilterField value={filter} onChange={setFilter} placeholder="Filter groups or departments" />
        <Box sx={{ maxHeight: 200, overflow: "auto", border: 1, borderColor: "divider", borderRadius: "10px", p: 1.25, display: "flex", flexDirection: "column", gap: 0.5 }}>
          {rows.map((d) => (
            <Box key={d.department} sx={{ display: "flex", flexWrap: "wrap", alignItems: "center" }}>
              <Box component="span" sx={{ width: 120, fontSize: 12, color: "text.secondary" }}>{d.department}</Box>
              {d.groups.map((g) => (
                <Tick
                  key={g.name}
                  label={`${g.name}${g.template !== editing?.name ? ` · ${g.template}` : ""}`}
                  checked={groups.has(g.name)}
                  onChange={(on) => { setGroups((cur) => { const s = new Set(cur); if (on) s.add(g.name); else s.delete(g.name); return s; }); }}
                />
              ))}
            </Box>
          ))}
        </Box>
        <Hint>A group uses one template. Ticking a group moves it here from the template shown next to it.</Hint>
      </Box>
      <Card variant="outlined" sx={{ p: 1.75, display: "flex", flexDirection: "column", gap: 0.75 }}>
        <Label>What this means</Label>
        <Text>{sentence(x)}</Text>
        <Box sx={{ maxHeight: 180, overflow: "auto" }}><CodeBlock>{yaml(name.trim() || "new template", x)}</CodeBlock></Box>
      </Card>
    </Modal>
  );
}

function DeleteTemplate({ t, view, onClose }: { t: TemplateRow; view: TemplatesView; onClose: () => void }) {
  const others = view.items.filter((o) => o.name !== t.name);
  const [to, setTo] = useState(others[0]?.name ?? "");
  const del = useApiSend(api.deleteTemplate);
  const used = t.groups.length + t.collections.length;
  return (
    <Modal
      open
      onClose={onClose}
      title={`Delete ${t.name}?`}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" color="error" loading={del.pending} onClick={() => { del.send({ moveTo: used ? to : null }, { params: { templateId: t.id }, done: (r) => r.message, then: onClose }); }}>Delete</Button>
        </>
      }
    >
      {used ? (
        <>
          <Text muted>{plural(t.groups.length, "group")} and {plural(t.collections.length, "collection")} use it. Move them to:</Text>
          <Pick id="td-to" label="Move to" value={to} options={others.map((o) => o.name)} onChange={setTo} />
        </>
      ) : <Text muted>No group or collection uses it.</Text>}
    </Modal>
  );
}

function TemplatePanel({ t, onClose, onEdit, onDuplicate, onDelete, onGroup }: { t: TemplateRow; onClose: () => void; onEdit: () => void; onDuplicate: () => void; onDelete: () => void; onGroup: (id: string) => void }) {
  return (
    <SidePanel
      open
      onClose={onClose}
      title={t.name}
      sub={`Access template${t.definition.local ? " · local accounts" : ""}`}
      footer={
        <>
          <Button color="error" startIcon={<Icon name="trash" fontSize="small" />} onClick={onDelete}>Delete</Button>
          <Box sx={{ flex: 1 }} />
          <Button startIcon={<Icon name="copy" fontSize="small" />} onClick={onDuplicate}>Duplicate</Button>
          <Button variant="contained" startIcon={<Icon name="pencil" fontSize="small" />} onClick={onEdit}>Edit template</Button>
        </>
      }
    >
      <Text>{t.description}</Text>
      <Card variant="outlined" sx={{ p: 1.5, fontSize: 13 }}>{sentence(t.definition)}</Card>
      <CodeBlock>{yaml(t.name, t.definition)}</CodeBlock>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
        <Label>Groups using it ({t.groups.length})</Label>
        {t.groups.length ? t.groups.map((g) => (
          <Box key={g.id} sx={{ fontSize: 13 }}>
            <Link component="button" type="button" onClick={() => { onGroup(g.id); }} sx={{ fontSize: 13, verticalAlign: "baseline" }}>{g.name}</Link>{" "}
            <Text muted>{g.department} · {n(g.members)}</Text>
          </Box>
        )) : <Text muted>No group uses it yet. Edit the template to add groups.</Text>}
      </Box>
      {t.collections.length ? (
        <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
          <Label>Collections using it</Label>
          {t.collections.map((c) => <Box key={c} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><Icon name="lock" fontSize="small" />{c}</Box>)}
        </Box>
      ) : null}
      {t.localAccounts.length ? (
        <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
          <Label>Local accounts</Label>
          {t.localAccounts.map((p) => <Link key={p.id} component={RouterLink} to={`/user/${p.id}`} underline="hover" color="inherit" sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={p.name} size={22} />{p.name}</Link>)}
        </Box>
      ) : null}
      <KeyValues items={[{ label: "Last reviewed", value: "Nov 30 by Rahul Verma" }]} />
    </SidePanel>
  );
}

export default function AccessTemplatesPage() {
  const q = useApiQuery(api.listTemplates);
  const [open, setOpen] = useState<string | null>(null);
  const [editor, setEditor] = useState<{ editing: string | null; from: string | null } | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [group, setGroup] = useState<string | null>(null);
  const byName = useMemo(() => new Map((q.data?.items ?? []).map((t) => [t.name, t])), [q.data]);
  const panel = open ? byName.get(open) : undefined;
  const toDelete = deleting ? byName.get(deleting) : undefined;

  return (
    <Section>
      <PageHeader
        title="Access templates"
        subtitle="Ready-made rules for how far up and across the organisation people can see. Each directory group uses one template; local accounts pick one when they are created."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setEditor({ editing: null, from: null }); }} disabled={!q.data}>New template</Button>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "repeat(3, 1fr)" } }}>
              {v.items.map((t) => (
                <Card key={t.id}>
                  <CardActionArea onClick={() => { setOpen(t.name); }} sx={{ p: 2.25, display: "flex", flexDirection: "column", alignItems: "stretch", gap: 1, height: "100%", justifyContent: "flex-start" }}>
                    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                      <IconBox icon={t.definition.conf === "Named people only" ? "lock" : "layers"} />
                      <Box sx={{ flex: 1 }} />
                      {t.definition.local ? <StatusChip label="Local accounts" tone="warn" /> : null}
                      <StatusChip label={plural(t.groups.length, "group")} tone="mut" />
                    </Box>
                    <Box component="b" sx={{ fontSize: 16 }}>{t.name}</Box>
                    <Text muted>{t.description}</Text>
                    <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Scope: {t.scope}</Box>
                    {t.groups.length ? <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{t.groups.slice(0, 4).map((g) => g.name).join(", ")}{t.groups.length > 4 ? ` +${String(t.groups.length - 4)} more` : ""}</Box> : null}
                  </CardActionArea>
                </Card>
              ))}
            </Box>
            {panel ? (
              <TemplatePanel
                t={panel}
                onClose={() => { setOpen(null); }}
                onEdit={() => { setOpen(null); setEditor({ editing: panel.name, from: null }); }}
                onDuplicate={() => { setOpen(null); setEditor({ editing: null, from: panel.name }); }}
                onDelete={() => { setOpen(null); setDeleting(panel.name); }}
                onGroup={setGroup}
              />
            ) : null}
            {editor ? (
              <TemplateEditor
                view={v}
                editing={editor.editing ? byName.get(editor.editing) ?? null : null}
                from={editor.from ? byName.get(editor.from) ?? null : null}
                onClose={() => { setEditor(null); }}
                onDelete={(t) => { setEditor(null); setDeleting(t.name); }}
              />
            ) : null}
            {toDelete ? <DeleteTemplate t={toDelete} view={v} onClose={() => { setDeleting(null); }} /> : null}
          </>
        )}
      </Loadable>
      {group ? <GroupPanel groupId={group} onClose={() => { setGroup(null); }} /> : null}
    </Section>
  );
}
