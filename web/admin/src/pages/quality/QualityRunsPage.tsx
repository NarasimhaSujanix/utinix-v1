// Testing & release › Evaluation runs (/quality/runs).
// Every run, newest first, and the “Start an evaluation run” dialog other pages open too.
// /quality/runs?new=<assistantId> opens the dialog for that assistant.
// Data: quality.listRuns, quality.startRun.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import * as api from "../../api/endpoints/quality";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { RunRow, RunsView } from "../../api/types/quality";
import type { Column } from "../../components";
import { CheckRow, Icon, Loadable, Modal, PageHeader, RowTable, Section, StatusChip, Text } from "../../components";

function RunForm({ v, assistantId, testSetId, onClose }: { v: RunsView; assistantId: string; testSetId: string; onClose: () => void }) {
  const [as, setAs] = useState(assistantId || v.assistants[0]?.id || "");
  const [target, setTarget] = useState<"draft" | "live">("draft");
  const [sets, setSets] = useState(v.testSets.filter((t) => t.id === testSetId || t.assistantId === (assistantId || "hr")).map((t) => t.id));
  const send = useApiSend(api.startRun);
  const navigate = useNavigate();
  return (
    <Modal open onClose={onClose} title="Start an evaluation run" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} loading={send.pending} onClick={() => { send.send({ assistantId: as, target, testSetIds: sets }, { done: (r) => r.message, then: (r) => { onClose(); void navigate(`/quality/run/${r.id ?? "0"}`); } }); }}>Start</Button></>}>
      <TextField select label="Assistant" value={as} onChange={(e) => { setAs(e.target.value); }}>{v.assistants.map((a) => <MenuItem key={a.id} value={a.id}>{a.name}</MenuItem>)}</TextField>
      <TextField select label="Version to test" value={target} onChange={(e) => { setTarget(e.target.value === "live" ? "live" : "draft"); }}>
        <MenuItem value="draft">Draft (unpublished changes)</MenuItem>
        <MenuItem value="live">Current live version</MenuItem>
      </TextField>
      <Box>
        <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary", mb: 0.5 }}>Test sets</Typography>
        {v.testSets.map((t) => (
          <CheckRow key={t.id} checked={sets.includes(t.id)} onChange={(on) => { setSets(on ? [...sets, t.id] : sets.filter((x) => x !== t.id)); }}>
            {t.name} <Box component="span" sx={{ color: "text.disabled" }}>({t.questions})</Box>
          </CheckRow>
        ))}
        <CheckRow checked disabled onChange={() => undefined}>Red-team – shared (always included)</CheckRow>
      </Box>
    </Modal>
  );
}

/** The “Start an evaluation run” dialog, with its own data. */
export function NewRun({ assistantId = "", testSetId = "", onClose }: { assistantId?: string; testSetId?: string; onClose: () => void }) {
  const q = useApiQuery(api.listRuns);
  return q.data ? <RunForm v={q.data} assistantId={assistantId} testSetId={testSetId} onClose={onClose} /> : null;
}

const columns: Column<RunRow & { id: string }>[] = [
  { label: "Run", width: "24%", render: (r) => <b>{r.assistant} {r.version}</b> },
  { label: "Date", width: "10%", render: (r) => r.date },
  { label: "Trigger", width: "18%", render: (r) => <Text muted>{r.trigger}</Text> },
  { label: "Correct", width: "9%", align: "right", render: (r) => `${String(r.correct)}%` },
  { label: "Refusals", width: "9%", align: "right", render: (r) => `${String(r.refusals)}%` },
  { label: "Leaks", width: "7%", align: "right", render: (r) => r.leaks },
  { label: "Result", width: "23%", render: (r) => <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><StatusChip label={r.running ? "Running" : r.pass ? "Ready" : "Blocked"} /><Text muted>{r.note}</Text></Box> },
];

export default function QualityRunsPage() {
  const q = useApiQuery(api.listRuns);
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const preset = params.get("new");
  const [open, setOpen] = useState(false);
  const close = () => { setOpen(false); if (preset !== null) setParams({}, { replace: true }); };
  return (
    <Section>
      <PageHeader
        title="Evaluation runs"
        subtitle="Each run asks every approved question and grades the answers. Open a run to see each question, the answer given and why it passed or failed."
        actions={<Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} disabled={!q.data} onClick={() => { setOpen(true); }}>Start a run</Button>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <RowTable rows={v.items.map((r) => ({ ...r, id: String(r.index) }))} columns={columns} onRowClick={(r) => { void navigate(`/quality/run/${String(r.index)}`); }} rowLabel={(r) => `Open ${r.assistant} ${r.version}`} />
            {open || preset !== null ? <RunForm v={v} assistantId={preset ?? ""} testSetId="" onClose={close} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
