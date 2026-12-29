// Testing & release › Playground (/quality/playground).
// Ask one question of two configurations side by side, blind by default, and vote.
// Data: quality.getPlayground, comparePlayground, votePlayground.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import * as api from "../../api/endpoints/quality";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { PlaygroundAnswers, PlaygroundView } from "../../api/types/quality";
import { Icon, Loadable, Meter, PageHeader, RowTable, Section, Text } from "../../components";

function Playground({ v }: { v: PlaygroundView }) {
  const [f, setF] = useState({ question: v.question, a: v.configsA[0] ?? "", b: v.configsB[0] ?? "", blind: true });
  const [out, setOut] = useState<PlaygroundAnswers | null>(null);
  const run = useApiSend(api.comparePlayground);
  const vote = useApiSend(api.votePlayground);
  const cast = (x: "A" | "B" | "tie") => { vote.send({ vote: x }, { done: (r) => r.message, then: () => { setOut(null); } }); };
  return (
    <>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 2 }}>
        <TextField label="Question" value={f.question} onChange={(e) => { setF({ ...f, question: e.target.value }); }} />
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
          <TextField select label="A" value={f.a} onChange={(e) => { setF({ ...f, a: e.target.value }); }}>{v.configsA.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
          <TextField select label="B" value={f.b} onChange={(e) => { setF({ ...f, b: e.target.value }); }}>{v.configsB.map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField>
        </Box>
        <Box sx={{ display: "flex", alignItems: "center" }}>
          <FormControlLabel sx={{ flex: 1, "& .MuiFormControlLabel-label": { fontSize: 13 } }} control={<Checkbox size="small" checked={f.blind} onChange={(_, on) => { setF({ ...f, blind: on }); }} />} label="Blind (hide which is which)" />
          <Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} loading={run.pending} onClick={() => { run.send(f, { then: setOut }); }}>Run both</Button>
        </Box>
      </Card>
      {out ? (
        <>
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { md: "1fr 1fr" } }}>
            {out.answers.map((x, i) => (
              <Card key={x.label} variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
                <b>{x.label}</b>
                <Box sx={{ fontSize: 14 }}>{x.text}</Box>
                <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>{x.meta}</Box>
                <Button size="small" sx={{ alignSelf: "flex-start" }} startIcon={<Icon name="tup" fontSize="small" />} onClick={() => { cast(i ? "B" : "A"); }}>Prefer {i ? "B" : "A"}</Button>
              </Card>
            ))}
          </Box>
          <Box sx={{ display: "flex", justifyContent: "center" }}><Button size="small" variant="text" onClick={() => { cast("tie"); }}>Both equal</Button></Box>
        </>
      ) : null}
      <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600 }}>Leaderboard (blind votes, 30 days)</Typography>
      <RowTable
        rows={v.leaderboard.map((x) => ({ ...x, id: x.config }))}
        columns={[
          { label: "Configuration", width: "50%", render: (x) => <b>{x.config}</b> },
          { label: "Votes", width: "15%", align: "right", render: (x) => x.votes },
          { label: "Win rate", width: "35%", render: (x) => <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><Box sx={{ flex: 1 }}><Meter pct={x.winRate} /></Box><Text muted>{x.winRate}%</Text></Box> },
        ]}
      />
    </>
  );
}

export default function QualityPlaygroundPage() {
  const q = useApiQuery(api.getPlayground);
  return (
    <Section>
      <PageHeader title="Playground" subtitle="Try a question against two models or two instruction versions side by side. Blind votes build a leaderboard." />
      <Loadable query={q}>{(v) => <Playground v={v} />}</Loadable>
    </Section>
  );
}
