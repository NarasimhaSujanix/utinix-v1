// Users & access › Joiners, movers and leavers (/access/lifecycle).
// Events from HR and the directory, handing over what a leaver or mover owns, and the rules that
// decide when access starts and ends.
// Data: access.getLifecycle, access.updateLifecycleRules, access.handOver.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { LifecycleEvent, LifecycleRules, LifecycleView } from "../../api/types/access";
import type { Column } from "../../components";
import { Icon, Loadable, Modal, PageHeader, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";

function RulesEditor({ view, onClose }: { view: LifecycleView; onClose: () => void }) {
  const [r, setR] = useState<LifecycleRules>(view.rules);
  const save = useApiSend(api.updateLifecycleRules);
  const pick = (k: "joiner" | "mover" | "leaver" | "local", label: string) => (
    <TextField select label={label} value={r[k]} onChange={(e) => { setR({ ...r, [k]: e.target.value }); }}>
      {view.options[k].map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
    </TextField>
  );
  const num = (k: "hand" | "warn" | "unused", label: string, min: number, max: number) => (
    <TextField type="number" label={label} value={r[k]} onChange={(e) => { setR({ ...r, [k]: Number(e.target.value) }); }} slotProps={{ htmlInput: { min, max } }} />
  );
  return (
    <Modal open wide onClose={onClose} title="Joiner, mover and leaver rules" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={save.pending} onClick={() => { save.send(r, { done: () => "Rules saved · apply from the next HRMS feed", then: onClose }); }}>Save rules</Button></>}>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        {pick("joiner", "Joiners get their department’s groups and template")}
        {pick("mover", "Movers lose their old groups")}
        {pick("leaver", "Leavers lose access")}
        {pick("local", "Local accounts")}
        {num("hand", "Ask for a handover this many days before", 1, 60)}
        {num("warn", "Warn sponsors this many days before an account ends", 1, 90)}
        {num("unused", "Suspend accounts unused for (days)", 30, 365)}
      </Box>
      <Text muted>Applied to the daily HRMS feed and to directory changes. Every change is recorded in the audit log.</Text>
    </Modal>
  );
}

function HandOver({ e, view, onClose }: { e: LifecycleEvent; view: LifecycleView; onClose: () => void }) {
  const [owners, setOwners] = useState<Record<string, string>>(() => Object.fromEntries(e.owns.map((o) => [o.name, view.people[0]?.name ?? ""])));
  const save = useApiSend(api.handOver);
  return (
    <Modal open onClose={onClose} title={`Hand over what ${e.person} owns`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={save.pending} onClick={() => { save.send({ owners }, { params: { eventId: e.id }, done: () => "Handed over · new owners told", then: onClose }); }}>Hand over</Button></>}>
      <Text muted>Choose a new owner for each item before {e.date}. They are told and can accept or pass it on.</Text>
      {e.owns.map((o) => (
        <Box key={o.name} sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Box sx={{ flex: 1, fontSize: 13 }}><b>{o.name}</b> <Text muted>{o.kind}</Text></Box>
          <TextField select size="small" value={owners[o.name] ?? ""} onChange={(ev) => { setOwners({ ...owners, [o.name]: ev.target.value }); }} slotProps={{ htmlInput: { "aria-label": `New owner for ${o.name}` } }} sx={{ width: 220 }}>
            {view.people.map((p) => <MenuItem key={p.id} value={p.name}>{p.name}</MenuItem>)}
          </TextField>
        </Box>
      ))}
    </Modal>
  );
}

const kindTone = (k: string) => (k === "Joiner" ? "ok" : k === "Mover" ? "sec" : "warn");

export default function AccessLifecyclePage() {
  const q = useApiQuery(api.getLifecycle);
  const [editing, setEditing] = useState(false);
  const [handing, setHanding] = useState<string | null>(null);
  const columns: Column<LifecycleEvent>[] = [
    { label: "Event", width: "11%", render: (e) => <StatusChip label={e.kind} tone={kindTone(e.kind)} /> },
    { label: "Person", width: "15%", render: (e) => <b>{e.person}</b> },
    { label: "Change", width: "22%", render: (e) => <Text>{e.change}</Text> },
    { label: "Date", width: "9%", render: (e) => <Text>{e.date}</Text> },
    { label: "What Utinix does", width: "29%", render: (e) => <Text>{e.action}</Text> },
    { label: "", width: "14%", align: "right", render: (e) => (e.status === "Needs action" ? <Button size="small" variant="contained" onClick={() => { setHanding(e.id); }}>Hand over</Button> : <StatusChip label={e.status} tone={e.status === "Done" ? "ok" : e.status === "Scheduled" ? "mut" : "warn"} />) },
  ];
  return (
    <Section>
      <PageHeader
        title="Joiners, movers and leavers"
        subtitle="Changes from HR and the directory are applied automatically. Anything a person owns is handed over before they leave or move."
        actions={<Button startIcon={<Icon name="sliders" fontSize="small" />} onClick={() => { setEditing(true); }} disabled={!q.data}>Rules</Button>}
      />
      <Loadable query={q}>
        {(v) => {
          const r = v.rules;
          const event = handing ? v.items.find((e) => e.id === handing) : undefined;
          const cards = [
            ["Joiners and movers", `Groups and template ${r.joiner.toLowerCase()} · old groups removed ${r.mover.toLowerCase()}`],
            ["Leavers", `Access ends ${r.leaver.toLowerCase()} · handover asked ${String(r.hand)} days before`],
            ["Local accounts", `${r.local} · sponsor warned ${String(r.warn)} days before · unused for ${String(r.unused)} days → suspended`],
          ];
          return (
            <>
              <StatGrid stats={v.stats} />
              <RowTable rows={v.items} columns={columns} />
              <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "repeat(3, 1fr)" } }}>
                {cards.map(([t, d]) => (
                  <Card key={t} variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 0.5 }}>
                    <Box component="b" sx={{ fontSize: 13 }}>{t}</Box>
                    <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{d}</Box>
                  </Card>
                ))}
              </Box>
              {editing ? <RulesEditor view={v} onClose={() => { setEditing(false); }} /> : null}
              {event ? <HandOver e={event} view={v} onClose={() => { setHanding(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
