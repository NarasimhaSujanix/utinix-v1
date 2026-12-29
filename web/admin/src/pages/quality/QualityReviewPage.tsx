// Testing & release › Review queue (/quality/review).
// Experts grade a sample of real answers. A graded answer can be added to the assistant's test
// set as a draft question; wrong answers go to the assistant owner.
// Data: quality.getReviewQueue, gradeAnswer, updateReviewSettings.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/quality";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ReviewItem, ReviewView } from "../../api/types/quality";
import { Icon, Loadable, PageHeader, Section, StatusChip, Text } from "../../components";

function ReviewCard({ x }: { x: ReviewItem }) {
  const [add, setAdd] = useState(false);
  const grade = useApiSend(api.gradeAnswer);
  const go = (g: "Wrong" | "Partly right" | "Correct") => { grade.send({ grade: g, addToTestSet: add }, { params: { requestId: x.requestId }, done: (r) => r.message }); };
  return (
    <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
        <Box component="code" sx={{ fontSize: 12 }}>{x.requestId}</Box>
        <Box component="b" sx={{ flex: 1 }}>{x.assistant}</Box>
        <StatusChip label={x.reason} tone="mut" />
      </Box>
      <Box sx={{ fontSize: 14 }}><b>Q:</b> {x.question}</Box>
      <Box sx={{ fontSize: 14, color: "text.secondary" }}><b>A:</b> {x.answer}</Box>
      <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Source: {x.source}</Box>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
        <FormControlLabel sx={{ flex: 1, "& .MuiFormControlLabel-label": { fontSize: 13 } }} control={<Checkbox size="small" checked={add} onChange={(_, on) => { setAdd(on); }} />} label="Add to test set" />
        <Button size="small" onClick={() => { go("Wrong"); }}>Wrong</Button>
        <Button size="small" onClick={() => { go("Partly right"); }}>Partly right</Button>
        <Button size="small" variant="contained" onClick={() => { go("Correct"); }}>Correct</Button>
      </Box>
    </Card>
  );
}

function Sampling({ v }: { v: ReviewView }) {
  const send = useApiSend(api.updateReviewSettings);
  return (
    <TextField select size="small" value={v.sampling} sx={{ width: 240 }} slotProps={{ htmlInput: { "aria-label": "Sampling" } }} onChange={(e) => { send.send({ sampling: e.target.value }, { done: (r) => r.message }); }}>
      {v.samplings.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}
    </TextField>
  );
}

export default function QualityReviewPage() {
  const q = useApiQuery(api.getReviewQueue);
  return (
    <Section>
      <PageHeader title="Review queue" subtitle="Experts grade a sample of real answers. Good examples become test questions; wrong ones go to the assistant owner." actions={q.data ? <Sampling v={q.data} /> : null} />
      <Loadable query={q}>
        {(v) => (v.items.length
          ? <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>{v.items.map((x) => <ReviewCard key={x.requestId} x={x} />)}</Box>
          : <Card variant="outlined" sx={{ p: 4, display: "flex", flexDirection: "column", alignItems: "center", gap: 1 }}><Icon name="check" /><Text muted>Queue is empty for today.</Text></Card>)}
      </Loadable>
    </Section>
  );
}
