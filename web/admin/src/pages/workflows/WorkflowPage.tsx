// Workflows › one workflow (/workflow/:id/:tab). Tabs: Builder, Runs, Settings, Versions.
// The builder draws the steps top to bottom, conditions as Yes and No branches side by side, with
// + between steps. Selecting a step opens it in the inspector on the right, where every change
// saves to the draft. Test run and Publish act on the draft; the live version keeps running.
// Data: workflows.getWorkflow, add/update/deleteWorkflowStep, testWorkflow, publishWorkflow,
// updateWorkflow, transferWorkflow, restoreWorkflowVersion.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useEffect, useState } from "react";
import { useLocation, useParams } from "react-router";
import { listUsers } from "../../api/endpoints/access";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { WfStep, WfStepType, WfTestResult, WorkflowDetail } from "../../api/types/workflows";
import {
  Callout, Columns, ConfirmDialog, Crumbs, Icon, KeyValues, Loadable, Modal, NavLink, PageHeader, PageTabs, Panel, PersonAvatar,
  RowTable, Section, SettingInput, SettingRow, SettingSelect, SettingSwitch, StatusChip, Text,
} from "../../components";
import { STEP_TYPES, TypeIcon, WST, wfStatus } from "./wfParts";

const sub = (s: WfStep, w: WorkflowDetail) =>
  s.t === "trigger" ? `${s.kind ?? ""} · ${s.detail ?? ""}`
    : s.t === "ai" ? `${s.task ?? ""} · ${s.asst ?? ""}`
    : s.t === "agent" ? `${w.options.agents.find((a) => a.id === s.agent)?.name ?? "Agent"} · within its limits`
    : s.t === "action" ? `${s.sys ?? ""} · ${s.op ?? ""}`
    : s.t === "approval" || s.t === "human" ? `${s.who ?? ""} · ${s.sla ?? ""}`
    : s.t === "cond" ? `${s.field ?? ""} ${s.op ?? ""}${s.val ? ` ${s.val}` : ""}`
    : s.t === "wait" ? (s.dur ?? "")
    : `${s.ch ?? ""} · ${s.to ?? ""}`;

interface CanvasProps { w: WorkflowDetail; sel: string | null; onSel: (id: string) => void; onAdd: (at: string, index: number) => void }

const Line = () => <Box sx={{ width: 2, height: 14, bgcolor: "text.disabled", opacity: 0.5, alignSelf: "center" }} />;

function Plus({ at, index, onAdd }: { at: string; index: number; onAdd: CanvasProps["onAdd"] }) {
  return (
    <>
      <Line />
      <IconButton size="small" aria-label="Add a step here" onClick={() => { onAdd(at, index); }} sx={{ alignSelf: "center", border: "1px dashed", borderColor: "divider", width: 26, height: 26 }}><Icon name="plus" sx={{ fontSize: 14 }} /></IconButton>
      <Line />
    </>
  );
}

function Node({ s, w, sel, onSel }: { s: WfStep; w: WorkflowDetail; sel: string | null; onSel: (id: string) => void }) {
  const [, label] = WST[s.t];
  const ai = s.t === "ai" || s.t === "agent";
  const changes = s.t === "action" && !/Read/.test(s.op ?? "");
  return (
    <ButtonBase
      onClick={() => { onSel(s.id); }}
      aria-label={`${label}: ${s.name}`}
      sx={{ display: "flex", gap: 1.25, alignItems: "flex-start", textAlign: "left", width: 280, maxWidth: "100%", alignSelf: "center", p: 1.25, borderRadius: 3, border: "1.5px solid", borderColor: sel === s.id ? "primary.main" : "divider", bgcolor: "background.paper", boxShadow: sel === s.id ? 3 : 0 }}
    >
      <TypeIcon t={s.t} />
      <Box sx={{ minWidth: 0, flex: 1 }}>
        <Box sx={{ fontSize: 11, color: "text.secondary", textTransform: "uppercase", letterSpacing: 0.4 }}>{label}</Box>
        <Box sx={{ fontSize: 13.5, fontWeight: 600 }}>{s.name}</Box>
        <Box sx={{ fontSize: 12, color: "text.secondary" }}>{sub(s, w)}</Box>
        {ai || changes ? <Box sx={{ mt: 0.75 }}><StatusChip label={ai ? "Guardrails" : "Changes data"} tone={ai ? "sec" : "warn"} /></Box> : null}
      </Box>
    </ButtonBase>
  );
}

function Col({ steps, at, ...p }: CanvasProps & { steps: WfStep[]; at: string }) {
  return (
    <Box sx={{ display: "flex", flexDirection: "column", alignItems: "stretch", minWidth: 0, flex: 1 }}>
      {steps.length ? null : <Plus at={at} index={0} onAdd={p.onAdd} />}
      {steps.map((s, i) => (
        <Box key={s.id} sx={{ display: "flex", flexDirection: "column" }}>
          <Node s={s} w={p.w} sel={p.sel} onSel={p.onSel} />
          {s.t === "cond" ? (
            <>
              <Line />
              <Box sx={{ display: "flex", gap: 2, borderTop: "2px solid", borderColor: "text.disabled", pt: 1 }}>
                {(["yes", "no"] as const).map((k) => (
                  <Box key={k} sx={{ flex: 1, display: "flex", flexDirection: "column", minWidth: 0 }}>
                    <Box sx={{ alignSelf: "center" }}><StatusChip label={k === "yes" ? "Yes" : "No"} tone={k === "yes" ? "ok" : "err"} /></Box>
                    <Col {...p} steps={s[k] ?? []} at={`${s.id}.${k}`} />
                    <Box sx={{ alignSelf: "center", fontSize: 11.5, color: "text.disabled" }}>{k === "no" && !(s.no ?? []).length ? "Continue" : "Then"}</Box>
                  </Box>
                ))}
              </Box>
            </>
          ) : null}
          <Plus at={at} index={i + 1} onAdd={p.onAdd} />
        </Box>
      ))}
    </Box>
  );
}

function Inspector({ w, s, onDelete }: { w: WorkflowDetail; s: WfStep | null; onDelete: (s: WfStep) => void }) {
  // The agent picker stores an id but shows names, so it sends its own PATCH.
  const upd = useApiSend(api.updateWorkflowStep);
  if (!s) {
    return (
      <Panel title="Pick a step" outlined>
        <Text muted>Select a step on the canvas to change it, or use + to add one.</Text>
        {STEP_TYPES.map((t) => <Box key={t} sx={{ display: "flex", gap: 1, alignItems: "flex-start" }}><TypeIcon t={t} size={24} /><Box sx={{ fontSize: 13 }}><b>{WST[t][1]}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{WST[t][3]}</Box></Box></Box>)}
      </Panel>
    );
  }
  const p = { ep: api.updateWorkflowStep, params: { workflowId: w.id, stepId: s.id } };
  const o = w.options;
  const input = (field: keyof WfStep, label: string, value?: string) => <Box><Text muted>{label}</Text><SettingInput key={`${s.id}.${field}`} {...p} field={field} label={label} value={value ?? (s[field] as string | undefined) ?? ""} /></Box>;
  const select = (field: keyof WfStep, label: string, options: string[]) => <Box><Text muted>{label}</Text><SettingSelect key={`${s.id}.${field}`} {...p} field={field} label={label} value={(s[field] as string | undefined) ?? ""} options={options} /></Box>;
  const agent = o.agents.find((a) => a.id === s.agent);
  return (
    <Panel outlined>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <TypeIcon t={s.t} size={24} /><Box sx={{ flex: 1, fontWeight: 700 }}>{WST[s.t][1]}</Box>
        {s.t !== "trigger" ? <IconButton size="small" aria-label="Delete step" onClick={() => { onDelete(s); }}><Icon name="trash" fontSize="small" /></IconButton> : null}
      </Box>
      {input("name", "Step name")}
      {s.t === "trigger" ? <>{select("kind", "Starts when", o.triggers)}{input("detail", "Detail")}<Text muted>Who may start it is set in <NavLink to={`/workflow/${w.id}/settings`}>Settings</NavLink>.</Text></> : null}
      {s.t === "ai" ? <>
        {select("task", "What the AI does", o.aiTasks)}{select("asst", "Uses", o.assistants)}
        {s.asst === "Lens document reader" ? <Text muted>Lens reads scans, photos and PDFs into fields. No assistant or chat needed.</Text> : null}
        {input("out", "Output")}
        <SettingRow label="Send to a person when unsure" note={`Below ${String(s.conf ?? 85)}% confidence`}><StatusChip label="On" tone="ok" /></SettingRow>
        <Callout>Input and output guardrails always run on AI steps. Personal data is masked by your <NavLink to="/guardrails/policies">policy</NavLink>.</Callout>
      </> : null}
      {s.t === "agent" ? <>
        <Box><Text muted>Agent</Text>
          <TextField select size="small" fullWidth value={s.agent ?? ""} slotProps={{ htmlInput: { "aria-label": "Agent" } }} onChange={(e) => { upd.send({ agent: e.target.value }, { params: { workflowId: w.id, stepId: s.id }, done: (r) => r.message }); }}>
            {o.agents.map((a) => <MenuItem key={a.id} value={a.id}>{a.name}</MenuItem>)}
          </TextField>
        </Box>
        {agent ? <KeyValues items={[{ label: "Autonomy", value: `L${String(agent.level)} · ${agent.levelLabel}` }, { label: "May use", value: agent.tools }]} /> : null}
        {agent ? <NavLink to={`/agent/${agent.id}`}>Open agent</NavLink> : null}
        <Callout>The agent keeps its own limits and approvals. If it stops, the workflow waits and the owner is told.</Callout>
      </> : null}
      {s.t === "action" ? <>{select("sys", "System", o.systems)}{input("op", "Operation")}{select("as", "Runs as", o.runsAs)}<Text muted>Allowed operations come from <NavLink to="/agents/tools">tool permissions</NavLink> and <NavLink to="/integrations/installed">installed connectors</NavLink>. A change needs an approval step before it.</Text></> : null}
      {s.t === "approval" || s.t === "human" ? <>
        {select("who", s.t === "approval" ? "Approver" : "Assigned to", o.designations)}
        {input("sla", "Deadline")}
        {s.t === "approval" ? input("second", "Second approver", s.second ?? "None") : input("form", "Form fields", s.form ?? "Comment, attachment")}
        <Text muted>Taken from the starter’s office hierarchy. When the deadline passes: remind, then escalate one level up.</Text>
      </> : null}
      {s.t === "cond" ? <>{input("field", "Value")}{select("op", "Test", o.tests)}{s.val !== undefined ? input("val", "Compared with") : null}</> : null}
      {s.t === "wait" ? <>{input("dur", "Wait for")}{input("esc", "Escalation", s.esc ?? "Tell the owner")}</> : null}
      {s.t === "notify" ? <>{select("ch", "Channel", o.channels)}{input("to", "To")}<Text muted>Messages outside the organisation use approved templates only.</Text></> : null}
    </Panel>
  );
}

function AddStep({ onPick, onClose }: { onPick: (t: WfStepType) => void; onClose: () => void }) {
  return (
    <Modal open wide onClose={onClose} title="Add a step">
      <Columns cols={2}>
        {STEP_TYPES.map((t) => (
          <ButtonBase key={t} onClick={() => { onPick(t); }} sx={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 0.75, p: 1.5, textAlign: "left", border: "1px solid", borderColor: "divider", borderRadius: 3 }}>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><TypeIcon t={t} size={24} /><b>{WST[t][1]}</b></Box>
            <Box sx={{ fontSize: 12, color: "text.secondary" }}>{WST[t][3]}</Box>
          </ButtonBase>
        ))}
      </Columns>
    </Modal>
  );
}

function TestRun({ w, onClose }: { w: WorkflowDetail; onClose: () => void }) {
  const send = useApiSend(api.testWorkflow);
  const [res, setRes] = useState<WfTestResult | null>(null);
  const [shown, setShown] = useState(0);
  useEffect(() => { send.send({}, { params: { workflowId: w.id }, then: setRes }); }, []); // eslint-disable-line react-hooks/exhaustive-deps -- runs once when the dialog opens
  useEffect(() => {
    if (!res || shown >= res.steps.length) return;
    const t = setTimeout(() => { setShown(shown + 1); }, 280);
    return () => { clearTimeout(t); };
  }, [res, shown]);
  return (
    <Modal open wide onClose={onClose} title={`Test run · ${w.name}`} footer={<Button onClick={onClose}>Close</Button>}>
      <Text muted>Runs this draft with sample data. Nothing is sent and no system is changed; approvals are answered “approve” automatically.</Text>
      {(res?.steps ?? []).map((s, i) => (
        <Box key={`${s.name}-${String(i)}`} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13, opacity: i < shown ? 1 : 0.6 }}>
          <TypeIcon t={s.type} size={22} /><Box sx={{ flex: 1 }}>{s.name}</Box>{i < shown ? <StatusChip label={s.result} tone="ok" /> : <Text muted>Waiting</Text>}
        </Box>
      ))}
      {res && shown >= res.steps.length ? <Callout><b>Test passed.</b> {res.summary}</Callout> : null}
    </Modal>
  );
}

function Publish({ w, onClose }: { w: WorkflowDetail; onClose: () => void }) {
  const send = useApiSend(api.publishWorkflow);
  const nv = w.version + 1;
  return (
    <Modal open onClose={onClose} title={`Publish v${String(nv)} of ${w.name}?`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({}, { params: { workflowId: w.id }, done: (r) => r.message, then: onClose }); }}>Send for sign-off and publish</Button></>}>
      {w.publishChecks.map((c) => <Box key={c.label} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><Box sx={{ flex: 1 }}>{c.label}</Box><StatusChip label={c.result} /></Box>)}
      <Text muted>Runs already started finish on v{w.version || nv}. New runs use v{nv}. The change is recorded in the audit log.</Text>
    </Modal>
  );
}

function Builder({ w }: { w: WorkflowDetail }) {
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState<{ at: string; index: number } | null>(null);
  const [deleting, setDeleting] = useState<WfStep | null>(null);
  const [dialog, setDialog] = useState<"test" | "publish" | null>(null);
  const add = useApiSend(api.addWorkflowStep);
  const del = useApiSend(api.deleteWorkflowStep);
  const find = (steps: WfStep[]): WfStep | null => {
    for (const s of steps) {
      if (s.id === sel) return s;
      const r = s.t === "cond" ? (find(s.yes ?? []) ?? find(s.no ?? [])) : null;
      if (r) return r;
    }
    return null;
  };
  const live = w.status === "Live" || w.status === "Pilot";
  return (
    <>
      <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1 }}>
        <Box sx={{ flex: 1 }}><Text muted>{w.stepCount} steps · {live ? `editing a draft of v${String(w.version + 1)}; v${String(w.version)} keeps running` : "draft"}</Text></Box>
        <Button size="small" variant="outlined" startIcon={<Icon name="play" fontSize="small" />} onClick={() => { setDialog("test"); }}>Test run</Button>
        <Button size="small" variant="contained" onClick={() => { setDialog("publish"); }}>Publish</Button>
      </Box>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 1fr) 340px" }, alignItems: "start" }}>
        <Box role="region" aria-label="Workflow canvas" sx={{ p: 2.5, borderRadius: 4, bgcolor: "action.hover", overflowX: "auto", display: "flex", flexDirection: "column" }}>
          <Col w={w} sel={sel} onSel={setSel} onAdd={(at, index) => { setAdding({ at, index }); }} steps={w.steps} at="root" />
          <Box sx={{ alignSelf: "center", fontSize: 12, color: "text.disabled" }}>End</Box>
        </Box>
        <Box sx={{ position: { lg: "sticky" }, top: 16 }}><Inspector w={w} s={find(w.steps)} onDelete={setDeleting} /></Box>
      </Box>
      {adding ? <AddStep onClose={() => { setAdding(null); }} onPick={(type) => { add.send({ ...adding, type }, { params: { workflowId: w.id }, done: () => "Step added · name it on the right", then: (s) => { setSel(s.id); setAdding(null); } }); }} /> : null}
      <ConfirmDialog
        open={deleting !== null}
        title={`Delete “${deleting?.name ?? ""}”?`}
        text={deleting?.t === "cond" ? "Both branches and their steps are deleted too." : "The step is removed from this draft. Published versions are not affected."}
        confirm="Delete step"
        pending={del.pending}
        onClose={() => { setDeleting(null); }}
        onConfirm={() => { if (deleting) del.send(undefined, { params: { workflowId: w.id, stepId: deleting.id }, done: (r) => r.message, then: () => { setDeleting(null); setSel(null); } }); }}
      />
      {dialog === "test" ? <TestRun w={w} onClose={() => { setDialog(null); }} /> : null}
      {dialog === "publish" ? <Publish w={w} onClose={() => { setDialog(null); }} /> : null}
    </>
  );
}

function Transfer({ w, onClose }: { w: WorkflowDetail; onClose: () => void }) {
  const users = useApiQuery(listUsers);
  const [ownerId, setOwner] = useState("");
  const send = useApiSend(api.transferWorkflow);
  return (
    <Modal open onClose={onClose} title={`Transfer ${w.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!ownerId} loading={send.pending} onClick={() => { send.send({ ownerId }, { params: { workflowId: w.id }, done: (r) => r.message, then: onClose }); }}>Send for approval</Button></>}>
      <TextField select label="New owner" value={ownerId} onChange={(e) => { setOwner(e.target.value); }}>
        {(users.data?.items ?? []).filter((u) => u.id !== w.ownerId).map((u) => <MenuItem key={u.id} value={u.id}>{u.name} · {u.department}</MenuItem>)}
      </TextField>
      <Text muted>The new owner and the department head approve the transfer.</Text>
    </Modal>
  );
}

function Settings({ w }: { w: WorkflowDetail }) {
  const p = { ep: api.updateWorkflow, params: { workflowId: w.id } };
  const [transfer, setTransfer] = useState(false);
  return (
    <Columns cols={2}>
      <Panel title="Starting" outlined>
        <SettingRow label="Who can start it" note={w.starts}><NavLink to="/access/groups">Groups</NavLink></SettingRow>
        <SettingRow label="Start form" note="Shown in the workspace and mobile app"><NavLink to="/workflows/forms">Forms</NavLink></SettingRow>
        <SettingRow label="Pause new runs" note="Runs already started finish"><SettingSwitch {...p} field="paused" label="Pause new runs" value={w.settings.paused} /></SettingRow>
      </Panel>
      <Panel title="Deadlines and identity" outlined>
        <Box><Text muted>Overall deadline</Text><SettingInput {...p} field="sla" label="Overall deadline" value={w.sla} /></Box>
        <SettingRow label="Working days" note="Skip Sundays, second Saturdays and state holidays"><SettingSwitch {...p} field="workingDays" label="Working days only" value={w.settings.workingDays} /></SettingRow>
        <SettingRow label="Service identity" note="Used by system actions that do not run as a person"><code>{w.settings.identity}</code></SettingRow>
        <SettingRow label="Tell the owner when" note="A run fails, is stopped, or misses its deadline"><SettingSwitch {...p} field="notifyOwner" label="Tell the owner" value={w.settings.notifyOwner} /></SettingRow>
      </Panel>
      <Panel title="Owner" outlined>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.25 }}>
          <PersonAvatar name={w.owner} size={32} />
          <Box sx={{ flex: 1 }}><NavLink to={`/user/${w.ownerId}`}>{w.owner}</NavLink><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{w.department}</Box></Box>
          <Button size="small" variant="outlined" onClick={() => { setTransfer(true); }}>Transfer</Button>
        </Box>
      </Panel>
      <Panel title="Records" outlined>
        <SettingRow label="Keep run history" note="Then archived to the records store"><SettingSelect {...p} field="retention" label="Keep run history" value={w.settings.retention} options={["3 years", "7 years"]} /></SettingRow>
        <NavLink to="/monitoring/audit">Audit log</NavLink>
      </Panel>
      {transfer ? <Transfer w={w} onClose={() => { setTransfer(false); }} /> : null}
    </Columns>
  );
}

function Versions({ w }: { w: WorkflowDetail }) {
  const send = useApiSend(api.restoreWorkflowVersion);
  return (
    <RowTable
      rows={w.versions.map((v) => ({ ...v, id: String(v.version) }))}
      empty="Not published yet"
      columns={[
        { label: "Version", width: "12%", render: (v) => `v${String(v.version)}` },
        { label: "Published", width: "18%", render: (v) => v.published },
        { label: "By", width: "22%", render: (v) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={v.by} size={22} />{v.by}</Box> },
        { label: "What changed", width: "34%", render: (v) => <Text>{v.change}</Text> },
        { label: "", width: "14%", align: "right", render: (v) => (v.running ? <StatusChip label="Running" tone="ok" /> : <Button size="small" onClick={() => { send.send({}, { params: { workflowId: w.id, version: String(v.version) }, done: (r) => r.message }); }}>Restore</Button>) },
      ]}
    />
  );
}

const TABS = ["builder", "runs", "settings", "versions"] as const;

export default function WorkflowPage() {
  const { id = "" } = useParams();
  const { pathname } = useLocation();
  const tab = TABS.find((t) => pathname.endsWith(`/${t}`)) ?? "builder";
  const q = useApiQuery(api.getWorkflow, { workflowId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Workflows", to: "/workflows/overview" }, { label: "All workflows", to: "/workflows/all" }]} />
      <Loadable query={q}>
        {(w) => (
          <>
            <PageHeader title={w.name} subtitle={w.description} actions={<><StatusChip label={w.status} /><StatusChip label={`v${String(w.version)}`} tone="mut" /></>} />
            <PageTabs tabs={[["builder", "Builder"], ["runs", "Runs"], ["settings", "Settings"], ["versions", "Versions"]].map(([k = "", label = ""]) => ({ label, to: `/workflow/${w.id}/${k}` }))} />
            {tab === "builder" ? <Builder w={w} /> : null}
            {tab === "runs" ? (
              <RowTable
                rows={w.runList}
                empty="No runs yet. Use Test run on the Builder tab."
                columns={[
                  { label: "Run", width: "12%", render: (r) => <NavLink to={`/wfrun/${r.id}`}>{r.id}</NavLink> },
                  { label: "Started", width: "20%", render: (r) => <Text>{r.started}</Text> },
                  { label: "Started by", width: "30%", render: (r) => <Text>{r.startedBy}</Text> },
                  { label: "Due", width: "12%", render: (r) => <Text>{r.due}</Text> },
                  { label: "Status", width: "26%", render: (r) => wfStatus(r.status) },
                ]}
              />
            ) : null}
            {tab === "settings" ? <Settings w={w} /> : null}
            {tab === "versions" ? <Versions w={w} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
