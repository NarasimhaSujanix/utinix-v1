// Testing & release › one evaluation run (/quality/run/:id).
// The scorecard against the release gate, the change since the previous run, and every
// question's result. A run that meets the gate can be sent for release to a second approver.
// Data: quality.getRun, rerunFailed, requestRelease, resultFeedback.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CircularProgress from "@mui/material/CircularProgress";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import * as api from "../../api/endpoints/quality";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { QuestionResult, RunDetail } from "../../api/types/quality";
import type { Column } from "../../components";
import { Callout, Icon, IconBox, KeyValues, Loadable, Modal, NavButton, PageHeader, RowTable, SegmentFilter, Section, SidePanel, StatusChip, Text, useNotify } from "../../components";
import { ScorecardCard } from "../assistants/AssistantPage";

const Lbl = ({ children }: { children: string }) => <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>{children}</Typography>;

function RequestRelease({ r, onClose }: { r: RunDetail; onClose: () => void }) {
  const [f, setF] = useState({ approverId: r.approvers[0]?.id ?? "", note: "Meets the release gate; no failed refusal or safety questions.", tellUsers: true });
  const send = useApiSend(api.requestRelease);
  const navigate = useNavigate();
  return (
    <Modal open onClose={onClose} title="Request release" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send(f, { params: { runIndex: String(r.index) }, done: (x) => x.message, then: () => { onClose(); void navigate("/quality/gates"); } }); }}>Send request</Button></>}>
      <KeyValues items={[{ label: "Assistant", value: r.assistant }, { label: "Version", value: `${r.version} · run ${r.date}` }, { label: "Change", value: r.change }, { label: "Gate", value: <StatusChip label="Ready" /> }]} />
      <TextField select label="Second approver" value={f.approverId} onChange={(e) => { setF({ ...f, approverId: e.target.value }); }}>{r.approvers.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}</TextField>
      <TextField label="Note for the approver" multiline minRows={2} value={f.note} onChange={(e) => { setF({ ...f, note: e.target.value }); }} />
      <FormControlLabel control={<Checkbox size="small" checked={f.tellUsers} onChange={(_, on) => { setF({ ...f, tellUsers: on }); }} />} label="Tell pilot users what changed" />
    </Modal>
  );
}

function ResultPanel({ r, x, onClose }: { r: RunDetail; x: QuestionResult; onClose: () => void }) {
  const fb = useApiSend(api.resultFeedback);
  const navigate = useNavigate();
  const send = (kind: "grader-wrong" | "send-to-owner") => { fb.send({ kind }, { params: { runIndex: String(r.index), questionId: x.id }, done: (m) => m.message, then: onClose }); };
  return (
    <SidePanel
      open
      onClose={onClose}
      title={x.id}
      sub={`${r.assistant} ${r.version} · ${x.category}`}
      icon={<IconBox icon={x.pass ? "check" : "x"} tone={x.pass ? "ok" : "err"} />}
      footer={<>
        {x.testSetId ? <Button startIcon={<Icon name="pencil" fontSize="small" />} onClick={() => { void navigate(`/quality/testset/${x.testSetId ?? ""}`); }}>Edit question</Button> : null}
        <Box sx={{ flex: 1 }} />
        {x.pass ? null : <><Button onClick={() => { send("grader-wrong"); }}>Grader is wrong</Button><Button variant="contained" onClick={() => { send("send-to-owner"); }}>Send to owner</Button></>}
      </>}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><StatusChip label={x.pass ? "Pass" : "Failed"} tone={x.pass ? "ok" : "err"} /><Text muted>{x.seconds.toFixed(1)} s</Text></Box>
      <Lbl>Question</Lbl><Box>{x.question}</Box>
      <Lbl>Expected answer</Lbl><Box sx={{ fontSize: 14 }}>{x.expected}</Box><Text muted>{x.source}</Text>
      <Lbl>Answer given</Lbl><Box sx={{ fontSize: 14 }}>{x.answer}</Box>
      <Lbl>Grader’s reason</Lbl><Box sx={{ fontSize: 14, color: x.pass ? "success.main" : "error.main" }}>{x.why}</Box>
    </SidePanel>
  );
}

function Run({ r }: { r: RunDetail }) {
  const [filter, setFilter] = useState("All");
  const [open, setOpen] = useState<QuestionResult | null>(null);
  const [releasing, setReleasing] = useState(false);
  const rerun = useApiSend(api.rerunFailed);
  const notify = useNotify();
  const rows = (filter === "Failed only" ? r.results.filter((x) => !x.pass) : r.results).map((x) => ({ ...x, qid: x.id, id: `${x.testSetId ?? ""}:${x.id}` }));
  const cols: Column<QuestionResult & { qid: string }>[] = [
    { label: "Question", width: "34%", render: (x) => <Box><Box sx={{ fontSize: 13 }}>{x.question}</Box><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}><code>{x.qid}</code> · {x.set}</Box></Box> },
    { label: "Category", width: "11%", render: (x) => <Box sx={{ fontSize: 12 }}>{x.category}</Box> },
    { label: "Answer given", width: "33%", render: (x) => <Box><Text muted={x.pass}>{x.answer}</Text>{x.pass ? null : <Box component="span" sx={{ display: "block", fontSize: 12, color: "error.main" }}>{x.why}</Box>}</Box> },
    { label: "Result", width: "10%", render: (x) => <StatusChip label={x.pass ? "Pass" : "Failed"} tone={x.pass ? "ok" : "err"} /> },
    { label: "Time", width: "6%", align: "right", render: (x) => `${x.seconds.toFixed(1)} s` },
    { label: "", width: "6%", align: "right", render: (x) => <IconButton size="small" aria-label="Open result" onClick={(e) => { e.stopPropagation(); setOpen({ ...x, id: x.qid }); }}><Icon name="right" fontSize="small" /></IconButton> },
  ];
  return (
    <>
      <PageHeader
        title={`${r.assistant} ${r.version}`}
        subtitle={`Run on ${r.date} · ${String(r.results.length)} sample results shown · grader: model + 5% expert check`}
        actions={<>
          <Button startIcon={<Icon name="retry" fontSize="small" />} onClick={() => { rerun.send({}, { params: { runIndex: String(r.index) }, done: (x) => x.message }); }}>Re-run failed</Button>
          <Button startIcon={<Icon name="dl" fontSize="small" />} onClick={() => { notify("Scorecard PDF downloaded"); }}>Download scorecard</Button>
          {r.pass
            ? <Button variant="contained" startIcon={<Icon name="arrow" fontSize="small" />} disabled={r.released} title={r.released ? "Already requested" : undefined} onClick={() => { setReleasing(true); }}>Request release</Button>
            : <Button variant="contained" disabled startIcon={<Icon name="lock" fontSize="small" />} title="Fix the failures first">Release blocked</Button>}
        </>}
      />
      <ScorecardCard s={r.scorecard} name={r.assistant} ownerId="" />
      {r.compare ? <Callout>{r.compare}</Callout> : null}
      <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1 }}>
        <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600, flex: 1 }}>Question results</Typography>
        <SegmentFilter label="Results" options={["All", "Failed only"]} value={filter} onChange={setFilter} />
      </Box>
      <RowTable rows={rows} columns={cols} onRowClick={(x) => { setOpen({ ...x, id: x.qid }); }} rowLabel={(x) => `Open ${x.qid}`} empty="No failures in this run." />
      {open ? <ResultPanel r={r} x={open} onClose={() => { setOpen(null); }} /> : null}
      {releasing ? <RequestRelease r={r} onClose={() => { setReleasing(false); }} /> : null}
    </>
  );
}

export default function QualityRunPage() {
  const { id = "0" } = useParams();
  const q = useApiQuery(api.getRun, { runIndex: id });
  const client = useQueryClient();
  const running = q.data?.running === true;
  const notify = useNotify();
  useEffect(() => {
    if (!running) return undefined;
    const t = setTimeout(() => {
      void client.invalidateQueries().then(() => {
        const d = client.getQueryData<RunDetail>([api.getRun.id, { runIndex: id }, {}]);
        if (d && !d.running) notify(`${d.assistant} ${d.version}: ${d.pass ? "meets the release gate" : "below the gate"}`);
      });
    }, 4200);
    return () => { clearTimeout(t); };
  }, [running, client, id, notify]);
  return (
    <Section>
      <Loadable query={q}>
        {(r) => (r.running ? (
          <>
            <PageHeader title={`${r.assistant} ${r.version}`} subtitle="Running on the Proof test runner…" />
            <Card variant="outlined" sx={{ p: 5, display: "flex", flexDirection: "column", alignItems: "center", gap: 2 }}>
              <CircularProgress size={28} />
              <Text muted>Asking every approved question and grading the answers. This page updates when the run finishes.</Text>
            </Card>
          </>
        ) : <Run r={r} />)}
      </Loadable>
      {q.isError ? <NavButton to="/quality/runs" label="All runs" /> : null}
    </Section>
  );
}
