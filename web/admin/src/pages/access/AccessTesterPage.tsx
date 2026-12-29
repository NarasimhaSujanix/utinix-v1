// Users & access › Permission tester (/access/tester).
// Pick a person and an assistant and see what they could search and do, and what a test
// question would get them. Opened from a person's page with ?user=…&assistant=…, it runs at once.
// Data: access.getTesterOptions, access.runPermissionTest.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link as RouterLink, useSearchParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { PermissionTestResult, TesterOptions } from "../../api/types/access";
import { Callout, Icon, Label, Loadable, PageHeader, Section, StatusChip, Text } from "../../components";

function Line({ ok, icon, children, aside }: { ok?: boolean; icon?: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
      <Box component="span" sx={{ display: "flex", color: ok === undefined ? "text.secondary" : ok ? "success.main" : "error.main" }}><Icon name={icon ?? (ok ? "check" : "x")} fontSize="small" /></Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>{children}</Box>
      {aside}
    </Box>
  );
}

function Result({ r }: { r: PermissionTestResult }) {
  const first = r.userName.split(" ")[0] ?? r.userName;
  const aud = r.audience;
  return (
    <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
      <Box sx={{ display: "flex", alignItems: "center" }}>
        <Box component="b" sx={{ flex: 1 }}>{r.userName} · {r.assistantName}</Box>
        <StatusChip label={r.blocked ? "Blocked" : "Pass"} tone={r.blocked ? "err" : "ok"} />
      </Box>
      <Label>Can {first} use this assistant?</Label>
      {r.canUseVia.length ? (
        <Line ok>Yes, through group {r.canUseVia.join(", ")}</Line>
      ) : (
        <Line ok={false} aside={<Button size="small" component={RouterLink} to={`/assistant/${r.assistantId}/rollout`}>Rollout</Button>}>
          No. None of their groups ({r.groups.join(", ") || "none"}) is in its audience{aud.length ? `: ${aud.slice(0, 5).join(", ")}${aud.length > 5 ? ` +${String(aud.length - 5)} more` : ""}` : " (nobody yet)"}.
        </Line>
      )}
      <Label>Collections searched</Label>
      {r.collections.map((c) => (
        <Line key={c.name} ok={c.on} aside={<Text muted>{c.on ? `searchable · ${c.via[0] ?? ""}` : c.confidential ? "confidential · not named" : "not shared with their groups"}</Text>}>{c.name}</Line>
      ))}
      <Label>Tools</Label>
      {r.tools.length ? r.tools.map((t) => (
        <Line key={t.name} icon={t.kind === "Read" ? "check" : "clock"} aside={<Text muted>{t.kind === "Read" ? `as ${first}` : "needs approval"}</Text>}>{t.name}</Line>
      )) : <Text muted>This assistant has no tools.</Text>}
      <Label>Features</Label>
      <Text>{r.features.on} of {r.features.total} allowed · {r.models.join(", ")} models</Text>
      {r.question ? (
        <Callout>
          {r.question.outcome === "cannot_open" ? `${first} can’t open ${r.assistantName}, so the question isn’t asked.`
            : r.question.outcome === "confidential_only" ? <>For “{r.question.text}”: the only matching documents are in <b>Board papers</b> (confidential). {first} would get “I couldn’t find that in the documents you can access.”</>
            : `For “${r.question.text}”: results would come only from the ${String(r.question.searchable)} searchable collections above.`}
        </Callout>
      ) : null}
      <Button size="small" component={RouterLink} to={`/user/${r.userId}/access`} sx={{ alignSelf: "flex-start" }}>Full effective access</Button>
    </Card>
  );
}

function Tester({ o }: { o: TesterOptions }) {
  const [params] = useSearchParams();
  const fromLink = params.get("user");
  const [userId, setUserId] = useState(fromLink ?? (o.people.some((p) => p.id === "u7") ? "u7" : o.people[0]?.id ?? ""));
  const [assistantId, setAssistantId] = useState(params.get("assistant") ?? o.assistants[0]?.id ?? "");
  const [question, setQuestion] = useState("Show me the board note on tariff petition");
  const [result, setResult] = useState<PermissionTestResult | null>(null);
  const run = useApiSend(api.runPermissionTest);
  const go = () => { run.send({ userId, assistantId, question }, { then: setResult }); };
  const ran = useRef(false);
  useEffect(() => {
    if (fromLink && !ran.current) { ran.current = true; go(); }
  });

  return (
    <Box sx={{ display: "flex", gap: 3, alignItems: "flex-start", flexWrap: "wrap" }}>
      <Card sx={{ flex: "1 1 320px", minWidth: 0, p: 2.25, display: "flex", flexDirection: "column", gap: 2 }}>
        <TextField select label="Person" value={userId} onChange={(e) => { setUserId(e.target.value); }}>
          {o.people.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}
        </TextField>
        <TextField select label="Assistant" value={assistantId} onChange={(e) => { setAssistantId(e.target.value); }}>
          {o.assistants.map((a) => <MenuItem key={a.id} value={a.id}>{a.name} · {a.status}</MenuItem>)}
        </TextField>
        <TextField label="Test question (optional)" value={question} onChange={(e) => { setQuestion(e.target.value); }} />
        <Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} loading={run.pending} onClick={go} sx={{ alignSelf: "flex-start" }}>Run test</Button>
      </Card>
      <Box sx={{ flex: "999 1 520px", minWidth: 0 }}>
        {result ? <Result r={result} /> : <Card sx={{ p: 4, textAlign: "center", color: "text.secondary" }}>Pick a person and run the test.</Card>}
      </Box>
    </Box>
  );
}

export default function AccessTesterPage() {
  const q = useApiQuery(api.getTesterOptions);
  return (
    <Section>
      <PageHeader title="Permission tester" subtitle="See exactly what a person can search and do, before you approve access." />
      <Loadable query={q}>{(o) => <Tester o={o} />}</Loadable>
    </Section>
  );
}
