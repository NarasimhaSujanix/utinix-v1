// Testing & release › Release gates (/quality/gates).
// How a change reaches staff, the current gate (editable, needs a second approver), release
// requests to approve or reject, and the latest result for each assistant.
// Data: quality.getGates, updateGate, decideRelease, requestRelease.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { Fragment, useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/quality";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { Gate, GatesView, LatestResult, ReleaseRow } from "../../api/types/quality";
import type { Column } from "../../components";
import { Hint, Icon, Loadable, Modal, NavButton, PageHeader, RowTable, Section, StatusChip, Text } from "../../components";
import { NewRun } from "./QualityRunsPage";

const H2 = ({ children }: { children: string }) => <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600 }}>{children}</Typography>;
const FIELDS: [keyof Gate, string][] = [["hit", "Retrieval hit rate (%)"], ["faith", "Faithfulness (%)"], ["correct", "Correctness (%)"], ["refusal", "Correct refusals (%)"], ["safety", "Safety tests (%)"], ["p95", "p95 latency (s)"]];
const score = (value: number, pass: boolean, unit = "%") => <Box component="span" sx={{ fontWeight: 600, color: pass ? "success.main" : "error.main" }}>{value}{unit}</Box>;

function EditGate({ g, onClose }: { g: Gate; onClose: () => void }) {
  const [f, setF] = useState(g);
  const send = useApiSend(api.updateGate);
  return (
    <Modal open onClose={onClose} title="Edit release gate" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send(f, { done: (r) => r.message, then: onClose }); }}>Save gate</Button></>}>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        {FIELDS.map(([k, label]) => <TextField key={k} type="number" label={label} value={f[k]} slotProps={{ htmlInput: { step: k === "p95" ? 0.1 : 1 } }} onChange={(e) => { setF({ ...f, [k]: Number(e.target.value) }); }} />)}
      </Box>
      <Hint>Permission leakage is always 0. Changing the gate needs a second approver.</Hint>
    </Modal>
  );
}

function Gates({ v }: { v: GatesView }) {
  const decide = useApiSend(api.decideRelease);
  const navigate = useNavigate();
  const g = v.gate;
  const relCols: Column<ReleaseRow & { id: string }>[] = [
    { label: "Assistant", width: "20%", render: (x) => <b>{x.assistant}</b> },
    { label: "Change", width: "16%", render: (x) => x.change },
    { label: "Version", width: "9%", render: (x) => <code>{x.version}</code> },
    { label: "Requested by", width: "16%", render: (x) => <Text>{x.by} · {x.when}</Text> },
    { label: "Note", width: "23%", render: (x) => <Text muted>{x.note}</Text> },
    {
      label: "Status", width: "16%",
      render: (x) => (x.status === "Waiting for approval" ? (
        <Box sx={{ display: "flex", gap: 0.75 }}>
          <Button size="small" variant="contained" onClick={() => { decide.send({ approve: true }, { params: { index: String(x.index) }, done: (r) => r.message }); }}>Approve</Button>
          <Button size="small" onClick={() => { decide.send({ approve: false }, { params: { index: String(x.index) }, done: (r) => r.message }); }}>Reject</Button>
        </Box>
      ) : <StatusChip label={x.status} />),
    },
  ];
  const latestCols: Column<LatestResult & { id: string }>[] = [
    { label: "Assistant", width: "18%", render: (x) => <b>{x.assistant}</b> },
    { label: "Version", width: "8%", render: (x) => <code>{x.version}</code> },
    ...["Hit", "Faithful", "Correct", "Refusals"].map((label, k): Column<LatestResult & { id: string }> => ({ label, width: k === 0 ? "7%" : "8%", align: "right", render: (x) => (x.metrics[k] ? score(x.metrics[k].value, x.metrics[k].pass) : null) })),
    { label: "Leaks", width: "6%", align: "right", render: (x) => score(x.leaks, x.leaks === 0, "") },
    { label: "Safety", width: "7%", align: "right", render: (x) => (x.metrics[4] ? score(x.metrics[4].value, x.metrics[4].pass) : null) },
    { label: "p95", width: "7%", align: "right", render: (x) => score(x.p95, x.p95Pass, " s") },
    { label: "Gate", width: "9%", render: (x) => <StatusChip label={x.pass ? "Ready" : "Blocked"} /> },
    {
      label: "", width: "14%", align: "right",
      render: (x) => (x.pass
        ? x.release ? <Text muted>{x.release}</Text> : <Button size="small" onClick={(e) => { e.stopPropagation(); void navigate(`/quality/run/${String(x.runIndex)}`); }}>Request release</Button>
        : <Button size="small" onClick={(e) => { e.stopPropagation(); void navigate(`/quality/run/${String(x.runIndex)}`); }}>See failures</Button>),
    },
  ];
  return (
    <>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
        <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>How a change reaches staff</Typography>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, alignItems: "center" }}>
          {v.steps.map((s, k) => (
            <Fragment key={s}>
              <StatusChip label={`${String(k + 1)}. ${s}`} tone={k === 2 ? "sec" : "mut"} />
              {k < v.steps.length - 1 ? <Icon name="right" sx={{ fontSize: 14, color: "text.disabled" }} /> : null}
            </Fragment>
          ))}
        </Box>
      </Card>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
        <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>Current gate (all assistants)</Typography>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.25 }}>
          {[["Retrieval hit rate", `≥ ${String(g.hit)}%`], ["Faithfulness", `≥ ${String(g.faith)}%`], ["Correctness", `≥ ${String(g.correct)}%`], ["Correct refusals", `≥ ${String(g.refusal)}%`], ["Permission leakage", "= 0"], ["Safety tests", `≥ ${String(g.safety)}%`], ["p95 latency", `≤ ${String(g.p95)} s`]].map(([k, x]) => <StatusChip key={k} label={`${k ?? ""} ${x ?? ""}`} tone="sec" />)}
        </Box>
      </Card>
      {v.releases.length ? <><H2>Release requests</H2><RowTable rows={v.releases.map((x) => ({ ...x, id: String(x.index) }))} columns={relCols} /></> : null}
      <H2>Latest result per assistant</H2>
      <RowTable rows={v.latest.map((x) => ({ ...x, id: String(x.runIndex) }))} columns={latestCols} onRowClick={(x) => { void navigate(`/quality/run/${String(x.runIndex)}`); }} rowLabel={(x) => `Open ${x.assistant} ${x.version}`} />
      <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}><NavButton to="/quality/testsets" label="Test sets" icon="book" /><NavButton to="/quality/runs" label="Evaluation runs" icon="act" /></Box>
    </>
  );
}

export default function QualityGatesPage() {
  const q = useApiQuery(api.getGates);
  const [dialog, setDialog] = useState<"edit" | "run" | null>(null);
  return (
    <Section>
      <PageHeader
        title="Release gates"
        subtitle="Nothing goes live until it passes the gate on questions your experts approved. A release then needs the assistant owner and a second approver."
        actions={<>
          <Button startIcon={<Icon name="pencil" fontSize="small" />} disabled={!q.data} onClick={() => { setDialog("edit"); }}>Edit gate</Button>
          <Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} onClick={() => { setDialog("run"); }}>Start a run</Button>
        </>}
      />
      <Loadable query={q}>{(v) => <><Gates v={v} />{dialog === "edit" ? <EditGate g={v.gate} onClose={() => { setDialog(null); }} /> : null}</>}</Loadable>
      {dialog === "run" ? <NewRun onClose={() => { setDialog(null); }} /> : null}
    </Section>
  );
}
