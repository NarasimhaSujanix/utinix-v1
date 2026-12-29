// Pieces the Agents pages share: level and run-status chips, and the stop dialogs.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/agents";
import { useApiSend } from "../../api/hooks";
import type { AgentRunRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, Modal, NavLink, StatusChip, Text } from "../../components";

export const levelChip = (level: number, label: string) => <StatusChip label={`L${String(level)} · ${label}`} tone={level >= 3 ? "sec" : "pri"} />;

export function runStatus(s: string) {
  const tone = /Running/.test(s) ? "pri" : /Waiting/.test(s) ? "warn" : s === "Completed" ? "ok" : "err";
  return <StatusChip label={s} tone={tone} />;
}

export const runColumns: Column<AgentRunRow>[] = [
  { label: "Run", width: "10%", render: (r) => <NavLink to={`/agentrun/${r.id}`}>{r.id}</NavLink> },
  { label: "Agent", width: "20%", render: (r) => r.agent },
  { label: "Started", width: "14%", render: (r) => <Text>{r.started}</Text> },
  { label: "Trigger", width: "14%", render: (r) => <Text>{r.trigger}</Text> },
  { label: "Step", width: "22%", render: (r) => <Text>{r.step}</Text> },
  { label: "Cost", width: "8%", align: "right", render: (r) => `₹ ${String(r.cost)}` },
  { label: "Status", width: "12%", render: (r) => runStatus(r.status) },
];

/** “Stop run R-…?” with the consequence spelled out. */
export function StopRun({ runId, onClose }: { runId: string | null; onClose: () => void }) {
  const send = useApiSend(api.stopAgentRun);
  return (
    <ConfirmDialog
      open={runId !== null}
      title={`Stop run ${runId ?? ""}?`}
      text="Steps already done stay done. The owner is told, and the stop is recorded with your name."
      confirm="Stop the run"
      pending={send.pending}
      onClose={onClose}
      onConfirm={() => { if (runId) send.send({}, { params: { runId }, done: (r) => r.message, then: onClose }); }}
    />
  );
}

export function StopAll({ onClose }: { onClose: () => void }) {
  const [reason, setReason] = useState("");
  const send = useApiSend(api.stopAllAgents);
  return (
    <Modal open onClose={onClose} title="Stop all agents" footer={<><Button onClick={onClose}>Cancel</Button><Button color="error" variant="contained" loading={send.pending} onClick={() => { send.send({ reason }, { done: (r) => r.message, then: onClose }); }}>Request stop</Button></>}>
      <Box>Every running agent stops after its current step, and all schedules pause. Assistants keep working.</Box>
      <Callout severity="error">Needs a second security admin to confirm within 10 minutes.</Callout>
      <TextField label="Reason" placeholder="e.g. Suspected misuse of SMS gateway" value={reason} onChange={(e) => { setReason(e.target.value); }} />
    </Modal>
  );
}

export function StopDepartment({ departments, onClose }: { departments: string[]; onClose: () => void }) {
  const [department, setD] = useState(departments[0] ?? "");
  const send = useApiSend(api.stopDepartmentAgents);
  return (
    <Modal open onClose={onClose} title="Stop a department’s agents" footer={<><Button onClick={onClose}>Cancel</Button><Button color="error" variant="contained" loading={send.pending} onClick={() => { send.send({ department }, { done: (r) => r.message, then: onClose }); }}>Stop</Button></>}>
      <TextField select label="Department" value={department} onChange={(e) => { setD(e.target.value); }}>{departments.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}</TextField>
      <Text muted>Running agents stop after their current step. Scheduled runs are paused until you resume them.</Text>
    </Modal>
  );
}
