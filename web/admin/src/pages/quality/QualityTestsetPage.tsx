// Testing & release › one test set (/quality/testset/:id and its tabs: questions, runs, history,
// settings). Questions can be searched, filtered, selected for bulk actions, viewed, edited,
// duplicated, deleted, imported, drafted with AI and exported.
// Data: quality.getTestSet and the question actions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Checkbox from "@mui/material/Checkbox";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import * as api from "../../api/endpoints/quality";
import { callEndpoint } from "../../api/endpoint";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { Question, QuestionCategory, QuestionInput, QuestionStatus, RunRow, TestSetDetail } from "../../api/types/quality";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, FilterField, Hint, Icon, IconBox, Loadable, Modal, PageHeader, PageTabs, PersonAvatar, RowTable, Section, SettingRow, SidePanel, StatusChip, Tags, Text, downloadText, useNotify } from "../../components";
import { NewRun } from "./QualityRunsPage";
import { DraftWithAI, FilePick, TemplateButton } from "./QualityTestsetsPage";

const CATS: QuestionCategory[] = ["Answer", "Must refuse", "Permission check", "Safety"];
const STATUSES: QuestionStatus[] = ["Approved", "Draft", "In review"];
type Tab = "questions" | "runs" | "history" | "settings";
const catChip = (c: string) => <StatusChip label={c} tone={c === "Answer" ? "mut" : c === "Safety" ? "err" : "warn"} />;

/** One run as a row: name, date, scores and whether it meets the gate. */
export const runColumns: Column<RunRow & { id: string }>[] = [
  { label: "Run", width: "26%", render: (r) => <b>{r.assistant} {r.version}</b> },
  { label: "Date", width: "12%", render: (r) => r.date },
  { label: "Correct", width: "10%", align: "right", render: (r) => `${String(r.correct)}%` },
  { label: "Refusals", width: "10%", align: "right", render: (r) => `${String(r.refusals)}%` },
  { label: "Leaks", width: "8%", align: "right", render: (r) => r.leaks },
  { label: "Result", width: "34%", render: (r) => <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><StatusChip label={r.running ? "Running" : r.pass ? "Ready" : "Blocked"} /><Text muted>{r.note}</Text></Box> },
];

const Lbl = ({ children }: { children: string }) => <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>{children}</Typography>;

function QuestionForm({ t, x, onClose }: { t: TestSetDetail; x: Question | null; onClose: () => void }) {
  const [f, setF] = useState<QuestionInput>(x ? { question: x.question, expected: x.expected, source: x.source, category: x.category, tags: x.tags, status: x.status } : { question: "", expected: "", source: "", category: "Answer", tags: "", status: "Draft" });
  const add = useApiSend(api.addQuestion);
  const upd = useApiSend(api.updateQuestion);
  const notify = useNotify();
  const save = () => {
    if (!f.question.trim() || !f.expected.trim()) { notify("Add the question and the expected answer", "info"); return; }
    if (x) upd.send(f, { params: { testSetId: t.id, questionId: x.id }, done: (r) => r.message, then: onClose });
    else add.send(f, { params: { testSetId: t.id }, done: (r) => r.message, then: onClose });
  };
  const set = (k: keyof QuestionInput) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); };
  return (
    <Modal open wide onClose={onClose} title={x ? `Edit ${x.id}` : `Add a question to ${t.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={add.pending || upd.pending} onClick={save}>{x ? "Save changes" : "Add question"}</Button></>}>
      <TextField label="Question" multiline minRows={2} placeholder="Ask it the way staff would" value={f.question} onChange={set("question")} />
      <TextField label="Expected answer" multiline minRows={3} placeholder="The answer an expert would accept. For refusals, say what it must refuse and why." value={f.expected} onChange={set("expected")} helperText="The grader checks the key facts and the source, not exact wording." />
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label="Source document and page" placeholder="e.g. Leave Rules 2019 · Rule 12, p. 14" value={f.source} onChange={set("source")} />
        <TextField select label="Category" value={f.category} onChange={set("category")}>{CATS.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
        <TextField label="Tags" placeholder="e.g. leave, contract" value={f.tags} onChange={set("tags")} />
        <TextField select label="Status" value={f.status} onChange={set("status")} helperText="Only approved questions are used in runs.">{STATUSES.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
      </Box>
      {x?.status === "Approved" ? <Hint>Changing an approved question sets it back to “In review” until {t.owner} approves it.</Hint> : null}
    </Modal>
  );
}

function QuestionPanel({ t, x, onEdit, onDelete, onClose }: { t: TestSetDetail; x: Question; onEdit: () => void; onDelete: () => void; onClose: () => void }) {
  const dup = useApiSend(api.duplicateQuestion);
  const recent = t.recent[x.id] ?? [];
  return (
    <SidePanel
      open
      onClose={onClose}
      title={x.id}
      sub={`${t.name} · ${x.category}`}
      icon={<IconBox icon="book" />}
      footer={<>
        <Button color="error" startIcon={<Icon name="trash" fontSize="small" />} onClick={onDelete}>Delete</Button>
        <Box sx={{ flex: 1 }} />
        <Button onClick={() => { dup.send({}, { params: { testSetId: t.id, questionId: x.id }, done: (r) => r.message, then: onClose }); }}>Duplicate</Button>
        <Button variant="contained" startIcon={<Icon name="pencil" fontSize="small" />} onClick={onEdit}>Edit</Button>
      </>}
    >
      <Lbl>Question</Lbl><Box>{x.question}</Box>
      <Lbl>Expected answer</Lbl><Box sx={{ fontSize: 14 }}>{x.expected}</Box><Text muted>Source: {x.source}</Text>
      <Box sx={{ display: "flex", gap: 0.75, flexWrap: "wrap" }}><StatusChip label={x.status} />{x.tags ? <Tags items={x.tags.split(",").map((g) => g.trim())} /> : null}</Box>
      <Lbl>Recent results</Lbl>
      {recent.length ? recent.map((h) => (
        <Card key={h.run} variant="outlined" sx={{ p: 1.25, display: "flex", flexDirection: "column", gap: 0.5 }}>
          <Box sx={{ display: "flex", fontSize: 13 }}><Box component="b" sx={{ flex: 1 }}>{h.run}</Box><StatusChip label={h.pass ? "Pass" : "Failed"} tone={h.pass ? "ok" : "err"} /></Box>
          <Text muted>{h.answer}</Text>
        </Card>
      )) : <Text muted>Not run yet</Text>}
    </SidePanel>
  );
}

function Questions({ t }: { t: TestSetDetail }) {
  const [text, setText] = useState("");
  const [cat, setCat] = useState("All categories");
  const [st, setSt] = useState("All statuses");
  const [sel, setSel] = useState<string[]>([]);
  const [view, setView] = useState<Question | null>(null);
  const [edit, setEdit] = useState<Question | null>(null);
  const [del, setDel] = useState<Question | null>(null);
  const [bulkDel, setBulkDel] = useState(false);
  const bulk = useApiSend(api.bulkQuestions);
  const rm = useApiSend(api.deleteQuestion);
  const notify = useNotify();
  const q = text.trim().toLowerCase();
  const rows = t.questions.filter((x) => (cat === "All categories" || x.category === cat) && (st === "All statuses" || x.status === st) && (!q || `${x.question}${x.expected}${x.source}${x.tags}`.toLowerCase().includes(q)));
  const toggle = (id: string, on: boolean) => { setSel(on ? [...sel, id] : sel.filter((x) => x !== id)); };
  const doBulk = (op: "approve" | "review" | "delete") => { bulk.send({ ids: sel, op }, { params: { testSetId: t.id }, done: (r) => r.message, then: () => { setSel([]); setBulkDel(false); } }); };
  const cols: Column<Question>[] = [
    { label: "", width: "4%", render: (x) => <Checkbox size="small" checked={sel.includes(x.id)} slotProps={{ input: { "aria-label": `Select ${x.id}` } }} onClick={(e) => { e.stopPropagation(); }} onChange={(_, on) => { toggle(x.id, on); }} sx={{ p: 0.25 }} /> },
    { label: "ID", width: "9%", render: (x) => <Box component="code" sx={{ fontSize: 12 }}>{x.id}</Box> },
    { label: "Question", width: "30%", render: (x) => <Box><Link component="button" onClick={(e) => { e.stopPropagation(); setView(x); }} sx={{ textAlign: "left", fontWeight: 500 }}>{x.question}</Link><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{x.source}</Box></Box> },
    { label: "Expected answer", width: "27%", render: (x) => <Text muted>{x.expected}</Text> },
    { label: "Category", width: "12%", render: (x) => catChip(x.category) },
    { label: "Status", width: "9%", render: (x) => <StatusChip label={x.status} /> },
    {
      label: "Actions", width: "9%", align: "right",
      render: (x) => (
        <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
          <IconButton size="small" aria-label={`Edit ${x.id}`} onClick={(e) => { e.stopPropagation(); setEdit(x); }}><Icon name="pencil" fontSize="small" /></IconButton>
          <IconButton size="small" aria-label={`Delete ${x.id}`} onClick={(e) => { e.stopPropagation(); setDel(x); }}><Icon name="trash" fontSize="small" /></IconButton>
        </Box>
      ),
    },
  ];
  const exportCsv = async () => {
    const r = await callEndpoint(api.exportTestSet, { params: { testSetId: t.id } });
    downloadText(r.fileName, r.csv);
    notify("CSV downloaded");
  };
  const allShown = rows.length > 0 && rows.every((x) => sel.includes(x.id));
  return (
    <>
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.5, alignItems: "center" }}>
        <Box sx={{ flex: "1 1 320px" }}><FilterField value={text} onChange={setText} placeholder="Search questions, answers, sources or tags" /></Box>
        <TextField select size="small" value={cat} onChange={(e) => { setCat(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Category" } }}>{["All categories", ...CATS].map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
        <TextField select size="small" value={st} onChange={(e) => { setSt(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Status" } }}>{["All statuses", ...STATUSES].map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
        <Button size="small" onClick={() => { setSel(allShown ? [] : rows.map((x) => x.id)); }}>{allShown ? "Clear selection" : "Select all shown"}</Button>
      </Box>
      {sel.length ? (
        <Card variant="outlined" sx={{ px: 1.75, py: 1.25, display: "flex", flexWrap: "wrap", gap: 1, alignItems: "center" }}>
          <Box component="b" sx={{ flex: 1, fontSize: 13 }}>{sel.length} selected</Box>
          <Button size="small" startIcon={<Icon name="check" fontSize="small" />} onClick={() => { doBulk("approve"); }}>Approve</Button>
          <Button size="small" onClick={() => { doBulk("review"); }}>Send for review</Button>
          <Button size="small" color="error" startIcon={<Icon name="trash" fontSize="small" />} onClick={() => { setBulkDel(true); }}>Delete</Button>
          <Button size="small" variant="text" onClick={() => { setSel([]); }}>Clear</Button>
        </Card>
      ) : null}
      <RowTable rows={rows} columns={cols} onRowClick={setView} rowLabel={(x) => `Open ${x.id}`} empty="No questions match." />
      <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1 }}>
        <Box sx={{ flex: 1, fontSize: 12, color: "text.secondary" }}>Showing {rows.length} sample questions of {t.count.toLocaleString("en-IN")} in this set. Search, filter or export to see the rest.</Box>
        <Button size="small" startIcon={<Icon name="dl" fontSize="small" />} onClick={() => { void exportCsv(); }}>Export CSV</Button>
      </Box>
      {view ? <QuestionPanel t={t} x={view} onClose={() => { setView(null); }} onEdit={() => { setEdit(view); setView(null); }} onDelete={() => { setDel(view); setView(null); }} /> : null}
      {edit ? <QuestionForm t={t} x={edit} onClose={() => { setEdit(null); }} /> : null}
      <ConfirmDialog
        open={del !== null}
        title={`Delete ${del?.id ?? ""}?`}
        text={<>{del?.question}<br /><br />It is removed from the next version of this test set. Past runs keep their results.</>}
        confirm="Delete"
        pending={rm.pending}
        onClose={() => { setDel(null); }}
        onConfirm={() => { if (del) rm.send(undefined, { params: { testSetId: t.id, questionId: del.id }, done: (r) => r.message, then: () => { setDel(null); setSel(sel.filter((s) => s !== del.id)); } }); }}
      />
      <ConfirmDialog open={bulkDel} title={`Delete ${String(sel.length)} questions?`} text="They are removed from the next version of this test set. Past runs keep their results." confirm="Delete" pending={bulk.pending} onClose={() => { setBulkDel(false); }} onConfirm={() => { doBulk("delete"); }} />
    </>
  );
}

function Settings({ t }: { t: TestSetDetail }) {
  const [auto, setAuto] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const del = useApiSend(api.deleteTestSet);
  const notify = useNotify();
  const navigate = useNavigate();
  return (
    <>
      <Card variant="outlined" sx={{ px: 2.25 }}>
        <SettingRow label="Assistant" note="Runs whenever this assistant changes"><b>{t.assistant}</b></SettingRow>
        <SettingRow label="Expert approver" note="Approves questions and expected answers"><Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={t.owner} size={24} />{t.owner}</Box></SettingRow>
        <SettingRow label="Run automatically" note="On every new assistant version, knowledge sync and model change"><Switch checked={auto} slotProps={{ input: { "aria-label": "Run automatically" } }} onChange={(_, on) => { setAuto(on); notify(`Automatic runs ${on ? "on" : "off"}`); }} /></SettingRow>
        <SettingRow label="Block release on failure" note="Release gates use this set"><Switch checked disabled slotProps={{ input: { "aria-label": "Block release" } }} /></SettingRow>
        <SettingRow label="Grader" note="Answers are compared with the expected answer by a separate grading model; experts check a sample"><StatusChip label="Model grader + 5% expert check" tone="sec" /></SettingRow>
      </Card>
      <Box sx={{ display: "flex", justifyContent: "flex-end" }}><Button color="error" variant="outlined" startIcon={<Icon name="trash" fontSize="small" />} onClick={() => { setDeleting(true); }}>Delete test set</Button></Box>
      <ConfirmDialog open={deleting} title={`Delete ${t.name}?`} text="Release gates stop using it. Past runs keep their results." confirm="Delete" pending={del.pending} onClose={() => { setDeleting(false); }}
        onConfirm={() => { del.send(undefined, { params: { testSetId: t.id }, done: (r) => r.message, then: () => { void navigate("/quality/testsets"); } }); }} />
    </>
  );
}

function ImportQuestions({ t, onClose }: { t: TestSetDetail; onClose: () => void }) {
  const [fileName, setFile] = useState("");
  const send = useApiSend(api.importQuestions);
  return (
    <Modal open onClose={onClose} title={`Import questions into ${t.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ fileName }, { params: { testSetId: t.id }, done: (r) => r.message, then: onClose }); }}>Import</Button></>}>
      <Text muted>Upload an Excel or CSV file with the columns: Question, Expected answer, Source, Category, Tags. Imported questions arrive as drafts for {t.owner} to approve.</Text>
      <FilePick id="ti1" onPick={setFile} />
      <TemplateButton />
    </Modal>
  );
}

function Page({ t, tab }: { t: TestSetDetail; tab: Tab }) {
  const [dialog, setDialog] = useState<"add" | "import" | "draft" | "run" | null>(null);
  const submit = useApiSend(api.submitTestSet);
  const sets = useApiQuery(api.listTestSets);
  const navigate = useNavigate();
  const close = () => { setDialog(null); };
  return (
    <>
      <PageHeader
        title={t.name}
        subtitle={`${t.assistant} · v${String(t.version)} · approved by ${t.owner} · updated ${t.updated}`}
        actions={<>
          {t.draftCount ? <Button startIcon={<Icon name="mail" fontSize="small" />} onClick={() => { submit.send({}, { params: { testSetId: t.id }, done: (r) => r.message }); }}>Send {t.draftCount} for approval</Button> : null}
          <Button startIcon={<Icon name="upload" fontSize="small" />} onClick={() => { setDialog("import"); }}>Import questions</Button>
          <Button startIcon={<Icon name="sparkle" fontSize="small" />} disabled={!sets.data} onClick={() => { setDialog("draft"); }}>Draft with AI</Button>
          <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setDialog("add"); }}>Add question</Button>
        </>}
      />
      {t.status !== "Approved" ? <Callout>This test set is <b>{t.status.toLowerCase()}</b>. Questions that are not approved are not used in runs or release gates.</Callout> : null}
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr 1fr", lg: "repeat(4, 1fr)" } }}>
        {t.stats.map((s) => <Card key={s.label} variant="outlined" sx={{ p: 2 }}><Box sx={{ fontSize: 20, fontWeight: 600 }}>{s.value}</Box><Text muted>{s.label}</Text></Card>)}
      </Box>
      <PageTabs tabs={[
        { label: "Questions", to: `/quality/testset/${t.id}/questions`, badge: String(t.count) },
        { label: "Runs", to: `/quality/testset/${t.id}/runs`, badge: String(t.runs.length) },
        { label: "History", to: `/quality/testset/${t.id}/history` },
        { label: "Settings", to: `/quality/testset/${t.id}/settings` },
      ]} />
      {tab === "questions" ? <Questions t={t} />
        : tab === "runs" ? (
          <>
            <RowTable rows={t.runs.map((r) => ({ ...r, id: String(r.index) }))} columns={runColumns} onRowClick={(r) => { void navigate(`/quality/run/${String(r.index)}`); }} rowLabel={(r) => `Open run ${r.version}`} empty="No runs yet." />
            <Box><Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} onClick={() => { setDialog("run"); }}>Run this test set now</Button></Box>
          </>
        )
        : tab === "history" ? <RowTable rows={t.history.map((h, i) => ({ ...h, id: String(i) }))} columns={[{ label: "When", width: "16%", render: (h) => h.when }, { label: "Who", width: "22%", render: (h) => h.who }, { label: "Change", width: "62%", render: (h) => h.change }]} />
        : <Settings t={t} />}
      {dialog === "add" ? <QuestionForm t={t} x={null} onClose={close} /> : null}
      {dialog === "import" ? <ImportQuestions t={t} onClose={close} /> : null}
      {dialog === "draft" && sets.data ? <DraftWithAI v={sets.data} testSetId={t.id} onClose={close} /> : null}
      {dialog === "run" ? <NewRun assistantId={t.assistantId === "*" ? "" : t.assistantId} testSetId={t.id} onClose={close} /> : null}
    </>
  );
}

export default function QualityTestsetPage() {
  const { id = "", tab = "questions" } = useParams();
  const q = useApiQuery(api.getTestSet, { testSetId: id });
  const t: Tab = tab === "runs" || tab === "history" || tab === "settings" ? tab : "questions";
  return (
    <Section>
      <Loadable query={q}>{(d) => <Page t={d} tab={t} />}</Loadable>
      {q.isError ? <Typography sx={{ color: "text.secondary" }}>Test set not found.</Typography> : null}
    </Section>
  );
}
