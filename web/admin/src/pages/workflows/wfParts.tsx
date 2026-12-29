// Pieces the Workflows pages share: step-type looks, run-status chips, and the New workflow and
// Reassign dialogs.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import { useNavigate } from "react-router";
import { listUsers } from "../../api/endpoints/access";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { WfStepType } from "../../api/types/workflows";
import { Icon, Modal, StatusChip, Text } from "../../components";
import { toneColors, type Tone } from "../../theme";

/** icon, label, tone, what it does */
export const WST: Record<WfStepType, [string, string, Tone, string]> = {
  trigger: ["zap", "Trigger", "pri", "What starts a run."],
  ai: ["sparkle", "AI step", "sec", "Extract, classify, check or draft with an assistant. Guardrails check input and output."],
  agent: ["bot", "Run an agent", "sec", "Hand a multi-step job to a governed agent, inside its limits."],
  action: ["plug", "System action", "ok", "Read or change a connected system, as the starter or a service identity."],
  approval: ["check", "Approval", "warn", "An officer approves, sends back or rejects. Chosen by designation."],
  human: ["user", "Task for a person", "warn", "Someone does work or fills in a form, with a deadline."],
  cond: ["filter", "Condition", "mut", "Split the path on a value from an earlier step."],
  wait: ["clock", "Wait or deadline", "mut", "Pause for a time, a date or an event. Escalate when a deadline passes."],
  notify: ["send", "Notify", "ok", "SMS, email, Teams, workspace or e-Office message."],
};
export const STEP_TYPES = Object.keys(WST).filter((k) => k !== "trigger") as WfStepType[];

export function TypeIcon({ t, size = 28 }: { t: WfStepType; size?: number }) {
  const theme = useTheme();
  const [bg, fg] = toneColors(theme.palette.mode, WST[t][2]);
  return <Box sx={{ width: size, height: size, borderRadius: "8px", bgcolor: bg, color: fg, display: "grid", placeItems: "center", flex: "none" }}><Icon name={WST[t][0]} fontSize="small" /></Box>;
}

export const wfStatus = (s: string) => (
  <StatusChip label={s} tone={/Completed|Running/.test(s) ? "ok" : /Waiting|Due/.test(s) ? "warn" : /Overdue|Failed|guardrail/.test(s) ? "err" : "mut"} />
);

export function NewWorkflow({ template, onClose }: { template?: { index: number; name: string; department: string }; onClose: () => void }) {
  const list = useApiQuery(api.listWorkflows);
  const tpl = useApiQuery(api.listWorkflowTemplates);
  const [name, setName] = useState(template ? `${template.name} (copy)` : "");
  const [department, setDept] = useState(template?.department ?? "Commercial");
  const [from, setFrom] = useState(template?.index ?? -1);
  const send = useApiSend(api.createWorkflow);
  const navigate = useNavigate();
  return (
    <Modal
      open
      onClose={onClose}
      title="New workflow"
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ name, department, template: from }, { done: () => "Draft created · test it before you publish", then: (w) => { onClose(); void navigate(`/workflow/${w.id}/builder`); } }); }}>Create draft</Button></>}
    >
      <TextField label="Name" placeholder="e.g. Load enhancement request" value={name} onChange={(e) => { setName(e.target.value); }} autoFocus />
      <TextField select label="Department" value={department} onChange={(e) => { setDept(e.target.value); }}>
        {(list.data?.departments ?? [department]).map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}
      </TextField>
      <TextField select label="Start from" value={from} onChange={(e) => { setFrom(Number(e.target.value)); }}>
        <MenuItem value={-1}>Blank: a trigger only</MenuItem>
        {(tpl.data?.items ?? []).map((t) => <MenuItem key={t.index} value={t.index}>Template: {t.name}</MenuItem>)}
      </TextField>
    </Modal>
  );
}

export function Reassign({ taskId, onClose }: { taskId: string; onClose: () => void }) {
  const users = useApiQuery(listUsers);
  const [assignee, setAssignee] = useState("");
  const [reason, setReason] = useState("");
  const send = useApiSend(api.reassignWorkflowTask);
  return (
    <Modal open onClose={onClose} title={`Reassign ${taskId}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!assignee} loading={send.pending} onClick={() => { send.send({ assignee, reason }, { params: { taskId }, done: (r) => r.message, then: onClose }); }}>Reassign</Button></>}>
      <TextField select label="New assignee" value={assignee} onChange={(e) => { setAssignee(e.target.value); }}>
        {(users.data?.items ?? []).map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}
      </TextField>
      <TextField label="Reason" placeholder="e.g. On leave until Dec 20" value={reason} onChange={(e) => { setReason(e.target.value); }} />
      <Text muted>The new person must hold the same designation or one above it.</Text>
    </Modal>
  );
}
