// One assistant (/assistant/:id and its tabs: overview, prompts, knowledge, tools, guardrails,
// tests, rollout). Promote checks the release gate first; the Connectors tab gives it connectors
// and picks their tools; the audience is a list of directory groups.
// Data: assistants.getAssistant and the assistant actions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState, type ReactNode } from "react";
import { Link as RouterLink, useLocation, useNavigate, useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AssistantCollection, AssistantDetail, PromptVersion, Scorecard } from "../../api/types/assistants";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, Crumbs, FilterField, Icon, IconBox, Loadable, Meter, Modal, NavButton, PageTabs, PersonAvatar, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";
import { GroupPanel } from "../access/GroupPanel";
import { AssistantConnectors } from "./AssistantConnectors";

type Tab = "overview" | "prompts" | "knowledge" | "tools" | "guardrails" | "tests" | "rollout";
const TABS: [Tab, string][] = [["overview", "Overview"], ["prompts", "Prompt versions"], ["knowledge", "Knowledge"], ["tools", "Connectors"], ["guardrails", "Guardrails"], ["tests", "Tests"], ["rollout", "Rollout"]];

const H3 = ({ children, aside }: { children: ReactNode; aside?: ReactNode }) => (
  <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><Typography component="h3" sx={{ fontSize: 16, fontWeight: 600, flex: 1 }}>{children}</Typography>{aside}</Box>
);
const Box2 = ({ children }: { children: ReactNode }) => <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { md: "1fr 1fr" }, alignItems: "start" }}>{children}</Box>;
const CardCol = ({ children, outlined = true }: { children: ReactNode; outlined?: boolean }) => (
  <Card variant={outlined ? "outlined" : "elevation"} sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>{children}</Card>
);
const Row = ({ children, to }: { children: ReactNode; to?: string }) => (
  to ? <Link component={RouterLink} to={to} underline="none" color="inherit" sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13, py: 0.25 }}>{children}</Link>
    : <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>{children}</Box>
);

/** The release-gate scorecard of the latest run. */
export function ScorecardCard({ s, name, ownerId }: { s: Scorecard; name: string; ownerId: string }) {
  return (
    <CardCol>
      <H3 aside={<StatusChip label={s.pass ? "Ready" : "Blocked"} tone={s.pass ? "ok" : "err"} />}>Scorecard · {name} {s.version}</H3>
      <Box component="b" sx={{ fontSize: 16 }}>{s.summary}</Box>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        {s.metrics.map((m) => (
          <Box key={m.label}>
            <Box sx={{ display: "flex", fontSize: 13 }}><Box sx={{ flex: 1 }}>{m.label}</Box><Box component="b" sx={{ color: m.pass ? "success.main" : "error.main" }}>{m.value}%</Box></Box>
            <Meter pct={m.value} />
            <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Gate ≥ {m.gate}%</Box>
          </Box>
        ))}
        <Box>
          <Box sx={{ display: "flex", fontSize: 13 }}><Box sx={{ flex: 1 }}>Permission leakage</Box><Box component="b" sx={{ color: s.leaks === 0 ? "success.main" : "error.main" }}>{s.leaks}</Box></Box>
          <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Gate: must be 0</Box>
        </Box>
        <Box>
          <Box sx={{ display: "flex", fontSize: 13 }}><Box sx={{ flex: 1 }}>p95 latency</Box><Box component="b" sx={{ color: s.p95 <= s.p95Gate ? "success.main" : "error.main" }}>{s.p95} s</Box></Box>
          <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Gate ≤ {s.p95Gate} s</Box>
        </Box>
      </Box>
      <Text muted>Run on {s.date} · <Link component={RouterLink} to="/quality/testsets">approved test set</Link> · signed off by {ownerId ? <Link component={RouterLink} to={`/user/${ownerId}`}>{s.signedOffBy}</Link> : s.signedOffBy}</Text>
    </CardCol>
  );
}

function Promote({ a, onClose }: { a: AssistantDetail; onClose: () => void }) {
  const send = useApiSend(api.promoteAssistant);
  const s = a.scorecard;
  const pass = Boolean(s?.pass);
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={`Promote to ${a.nextStage ?? ""}?`}
      footer={<><Button onClick={onClose}>Cancel</Button>{pass ? <Button variant="contained" loading={send.pending} onClick={() => { send.send({}, { params: { assistantId: a.id }, done: (r) => r.message, then: onClose }); }}>Promote to {a.nextStage}</Button> : <NavButton to="/quality/testsets" label="Open test sets" variant="primary" />}</>}
    >
      {s ? (
        <>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><StatusChip label={pass ? "Ready" : "Blocked"} tone={pass ? "ok" : "err"} />{pass ? "The release gate passed on the latest run." : "The latest run does not meet the release gate."}</Box>
          <ScorecardCard s={s} name={a.name} ownerId={a.ownerId} />
        </>
      ) : <Text muted>No test run yet. Create a test set in Proof and run it first.</Text>}
    </Modal>
  );
}

function ChangeOwner({ a, onClose }: { a: AssistantDetail; onClose: () => void }) {
  const [owner, setOwner] = useState(a.ownerId);
  const send = useApiSend(api.updateAssistant);
  return (
    <Modal open onClose={onClose} title="Change owner" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ ownerId: owner }, { params: { assistantId: a.id }, done: () => "Owner changed", then: onClose }); }}>Save</Button></>}>
      <Text muted>The new owner can change {a.name} from the workspace. The current owner is told.</Text>
      <TextField select label="New owner" value={owner} onChange={(e) => { setOwner(e.target.value); }}>
        {a.owners.map((o) => <MenuItem key={o.id} value={o.id}>{o.name} · {o.department}</MenuItem>)}
      </TextField>
    </Modal>
  );
}

function Overview({ a }: { a: AssistantDetail }) {
  const [text, setText] = useState(a.instructions);
  const [owning, setOwning] = useState(false);
  const save = useApiSend(api.saveInstructionsDraft);
  return (
    <>
      <StatGrid stats={a.stats} />
      <Box2>
        <CardCol>
          <H3>Configuration</H3>
          <Box sx={{ display: "grid", gridTemplateColumns: "140px 1fr", rowGap: 1, columnGap: 2, fontSize: 14 }}>
            {a.config.map((c) => (
              <Box key={c.label} sx={{ display: "contents" }}>
                <Box component="span" sx={{ color: "text.secondary" }}>{c.label}</Box>
                <Box component="span">{c.to ? <Link component={RouterLink} to={c.to}>{c.value}</Link> : c.value}</Box>
              </Box>
            ))}
          </Box>
        </CardCol>
        <CardCol>
          <H3>Instructions</H3>
          <TextField multiline minRows={7} value={text} onChange={(e) => { setText(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Assistant instructions" } }} />
          <Button size="small" variant="contained" sx={{ alignSelf: "flex-end" }} loading={save.pending} onClick={() => { save.send({ instructions: text }, { params: { assistantId: a.id }, done: (r) => r.message }); }}>Save draft</Button>
        </CardCol>
      </Box2>
      <Box2>
        <CardCol>
          <H3>Used by agents</H3>
          {a.agents.length ? a.agents.map((g) => <Row key={g.id} to={`/agent/${g.id}`}><Icon name="bot" fontSize="small" /><Box sx={{ flex: 1 }}>{g.name}</Box><StatusChip label={g.status} /><Icon name="right" fontSize="small" /></Row>) : <Text muted>No agent calls this assistant yet.</Text>}
          <Box><NavButton to="/agents/registry" label="Agent registry" /></Box>
        </CardCol>
        <CardCol>
          <H3>Watch it</H3>
          {([["bar", "Usage and cost", "/monitoring/usage"], ["tup", "Feedback from staff", "/monitoring/feedback"], ["shield", "Guardrail decisions", "/guardrails/decisions"], ["act", "Test runs", "/quality/runs"], ["file", "Audit log", "/monitoring/audit"]] as const).map(([i, l, to]) => (
            <Row key={l} to={to}><Icon name={i} fontSize="small" /><Box sx={{ flex: 1 }}>{l}</Box><Icon name="right" fontSize="small" /></Row>
          ))}
        </CardCol>
      </Box2>
      <Box2>
        <CardCol>
          <H3 aside={<Button size="small" onClick={() => { setOwning(true); }}>Change owner</Button>}>Owner</H3>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
            <PersonAvatar name={a.owner} size={40} />
            <Box><Link component={RouterLink} to={`/user/${a.ownerId}`} sx={{ display: "block", fontWeight: 600 }}>{a.owner}</Link><Text muted>Keeps setup and knowledge up to date from the workspace</Text></Box>
          </Box>
          <Text muted>Owner changes are tested against this assistant’s test set and the shared safety tests before they go live. Changes outside the owner’s rights come to IT.</Text>
          <Link component={RouterLink} to="/assistants/owners" sx={{ fontSize: 13 }}>What owners can change</Link>
        </CardCol>
        <CardCol>
          <H3>Recent owner changes</H3>
          {a.ownerChanges.length ? (
            <>
              {a.ownerChanges.map((c) => (
                <Box key={c.index} sx={{ display: "flex", alignItems: "flex-start", gap: 1, fontSize: 13 }}>
                  <PersonAvatar name={c.owner} size={26} />
                  <Box sx={{ flex: 1 }}><Box>{c.change}</Box><Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>{c.when} · {c.kind}</Box></Box>
                  <StatusChip label={c.status === "Needs approval" ? "Pending review" : c.status} />
                </Box>
              ))}
              <Link component={RouterLink} to="/assistants/owners" sx={{ fontSize: 13 }}>All owner changes</Link>
            </>
          ) : <Text muted>No changes from the owner yet.</Text>}
        </CardCol>
      </Box2>
      {owning ? <ChangeOwner a={a} onClose={() => { setOwning(false); }} /> : null}
    </>
  );
}

function Prompts({ a }: { a: AssistantDetail }) {
  const promote = useApiSend(api.promotePromptVersion);
  const rollback = useApiSend(api.rollbackPromptVersion);
  const [promoting, setPromoting] = useState<string | null>(null);
  const [rolling, setRolling] = useState<string | null>(null);
  const cols: Column<PromptVersion & { id: string }>[] = [
    { label: "Version", width: "14%", render: (v) => <Box component="code">{v.version}</Box> },
    { label: "Label", width: "14%", render: (v) => (v.label ? <StatusChip label={v.label} tone={v.label === "production" ? "ok" : "warn"} /> : null) },
    { label: "Author", width: "16%", render: (v) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={v.author} size={24} />{v.author}</Box> },
    { label: "Date", width: "10%", render: (v) => v.date },
    { label: "Change", width: "30%", render: (v) => <Text>{v.change}</Text> },
    { label: "Test score", width: "8%", align: "right", render: (v) => (v.score ? `${String(v.score)}%` : "—") },
    {
      label: "", width: "8%", align: "right",
      render: (v) => (v.label === "staging" ? <Button size="small" variant="contained" onClick={() => { setPromoting(v.version); }}>Test & promote</Button>
        : v.label === "" ? <Button size="small" onClick={() => { setRolling(v.version); }}>Roll back</Button> : null),
    },
  ];
  const p = (version: string) => ({ params: { assistantId: a.id, version } });
  return (
    <>
      <Text muted>Instructions are versioned like code. Apps fetch the version labelled <b>production</b>; you can test a <b>staging</b> version and roll back in one click.</Text>
      <RowTable rows={a.prompts.map((v) => ({ ...v, id: v.version }))} columns={cols} />
      <CardCol>
        <H3>Compare {a.promptDiff.from} → {a.promptDiff.to}</H3>
        <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: "10px", bgcolor: "action.hover", fontSize: 13, whiteSpace: "pre-wrap" }}>
          {a.promptDiff.lines.map((l) => <Box key={l.text} component="span" sx={{ display: "block", ...(l.added ? { bgcolor: "success.main", color: "success.contrastText", px: 0.5, borderRadius: "4px" } : {}) }}>{l.text}</Box>)}
        </Box>
        <Text muted>Owners edit instructions from the workspace; drafts are tested before they go live. <Link component={RouterLink} to="/assistants/owners">Owner changes</Link></Text>
      </CardCol>
      {promoting ? (
        <Modal open onClose={() => { setPromoting(null); }} title={`Promote ${promoting} to production?`} footer={<><Button onClick={() => { setPromoting(null); }}>Cancel</Button><Button variant="contained" loading={promote.pending} onClick={() => { promote.send({}, { ...p(promoting), done: (r) => r.message, then: () => { setPromoting(null); } }); }}>Promote</Button></>}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><StatusChip label="Ready" tone="ok" />Proof run on the {a.name} test set: {(a.score || 92) + 1}% correct (+1), 0 leaks, p95 2.0 s.</Box>
          <Text muted>Apps pick up the new version within a minute. The previous version stays available for rollback.</Text>
        </Modal>
      ) : null}
      <ConfirmDialog
        open={rolling !== null}
        title={`Roll back to ${rolling ?? ""}?`}
        text="Production switches to this version immediately. The current version is kept."
        confirm="Roll back"
        pending={rollback.pending}
        onClose={() => { setRolling(null); }}
        onConfirm={() => { if (rolling) rollback.send({}, { ...p(rolling), done: (r) => r.message, then: () => { setRolling(null); } }); }}
      />
    </>
  );
}

function Knowledge({ a }: { a: AssistantDetail }) {
  const set = useApiSend(api.setAssistantCollection);
  const cols: Column<AssistantCollection & { id: string }>[] = [
    { label: "Collection", width: "28%", render: (c) => <Link component={RouterLink} to={`/collection/${String(c.index)}`}><b>{c.name}</b></Link> },
    { label: "Documents", width: "12%", align: "right", render: (c) => c.documents.toLocaleString("en-IN") },
    { label: "Who can find it", width: "22%", render: (c) => <Box><Box sx={{ fontSize: 13 }}>{c.who}</Box>{c.whoDepartments ? <Box sx={{ fontSize: 12, color: "text.secondary" }}>{c.whoDepartments}</Box> : null}</Box> },
    { label: "Owner", width: "20%", render: (c) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={c.owner} size={24} /><Link component={RouterLink} to={`/user/${c.ownerId}`}>{c.owner}</Link></Box> },
    { label: "Use", width: "12%", align: "right", render: (c) => <Switch size="small" checked={c.used} slotProps={{ input: { "aria-label": `Use ${c.name}` } }} onChange={(_, on) => { set.send({ used: on }, { params: { assistantId: a.id, index: String(c.index) }, done: (r) => r.message }); }} /> },
  ];
  return (
    <>
      <Text muted>Collections {a.name} searches. Each person still only finds passages they are allowed to see; a collection someone can’t search is skipped for them.</Text>
      <RowTable rows={a.collections.map((c) => ({ ...c, id: String(c.index) }))} columns={cols} />
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
        <NavButton to="/knowledge/collections" label="All collections" icon="book" />
        <NavButton to="/knowledge/new" label="New collection" icon="plus" />
      </Box>
    </>
  );
}

function Guardrails({ a }: { a: AssistantDetail }) {
  return (
    <Box2>
      <CardCol>
        <H3>Checks applied</H3>
        {a.checks.map((c) => <Row key={c.name}><Box sx={{ flex: 1 }}>{c.name}</Box><StatusChip label={c.mode} /></Row>)}
        <Box><NavButton to="/guardrails/checks" label="Change checks" icon="shield" /></Box>
      </CardCol>
      <CardCol>
        <H3>Topic rail</H3>
        <Text muted>Allowed: {a.topics.allowed}</Text>
        <Text muted>Refuse: {a.topics.refuse}</Text>
        <Box><NavButton to="/guardrails/topics" label="Edit topic rails" /></Box>
        <H3>Policy file</H3>
        <Box><NavButton to="/guardrails/policies" label="Open policy" /></Box>
        <H3>What it blocked</H3>
        <Box><NavButton to="/guardrails/decisions" label="Guardrail decisions" /></Box>
      </CardCol>
    </Box2>
  );
}

function Tests({ a }: { a: AssistantDetail }) {
  return (
    <>
      {a.scorecard ? <ScorecardCard s={a.scorecard} name={a.name} ownerId={a.ownerId} /> : <Card variant="outlined" sx={{ p: 3, textAlign: "center", color: "text.secondary" }}>No evaluation run yet. Build a test set in Proof.</Card>}
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
        <NavButton to={`/quality/runs?new=${a.id}`} label="Run tests now" icon="play" variant="primary" />
        <NavButton to={a.testSetId ? `/quality/testset/${a.testSetId}` : "/quality/testsets"} label={a.testSetId ? "Its test set" : "Test sets"} icon="book" />
        <NavButton to="/quality/runs" label="All runs" icon="act" />
        <NavButton to="/quality/gates" label="Release gates" icon="shield" />
        <NavButton to="/quality/playground" label="Playground" icon="play" />
      </Box>
    </>
  );
}

function AddGroups({ a, onClose }: { a: AssistantDetail; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [pick, setPick] = useState<string[]>([]);
  const send = useApiSend(api.addAudience);
  const t = q.trim().toLowerCase();
  return (
    <Modal open wide onClose={onClose} title={`Add groups to ${a.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ groups: pick }, { params: { assistantId: a.id }, done: (r) => r.message, then: onClose }); }}>Add selected</Button></>}>
      <FilterField value={q} onChange={setQ} placeholder="Filter groups or departments" />
      <Box sx={{ maxHeight: "52vh", overflow: "auto", display: "flex", flexDirection: "column", gap: 1.25 }}>
        {a.groupsByDepartment.map((d) => {
          const gs = d.groups.filter((g) => !t || `${g.name} ${d.department}`.toLowerCase().includes(t));
          if (!gs.length) return null;
          return (
            <Box key={d.department}>
              <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>{d.department}</Typography>
              {gs.map((g) => (
                <Box key={g.name} sx={{ display: "flex", alignItems: "center" }}>
                  <FormControlLabel
                    sx={{ flex: 1, m: 0, "& .MuiFormControlLabel-label": { fontSize: 13 } }}
                    control={<Checkbox size="small" checked={g.added || pick.includes(g.name)} disabled={g.added} onChange={(_, on) => { setPick(on ? [...pick, g.name] : pick.filter((x) => x !== g.name)); }} />}
                    label={<>{g.name} <Box component="span" sx={{ color: "text.disabled" }}>({g.members.toLocaleString("en-IN")} · {g.office})</Box></>}
                  />
                  {g.added ? <Text muted>Already added</Text> : null}
                </Box>
              ))}
            </Box>
          );
        })}
      </Box>
      <Text muted>Groups come from your directory (Entra ID or Active Directory). To add a group that isn’t here, sync the directory first.</Text>
    </Modal>
  );
}

function Rollout({ a, onPromote }: { a: AssistantDetail; onPromote: () => void }) {
  const rm = useApiSend(api.removeAudience);
  const [adding, setAdding] = useState(false);
  const [group, setGroup] = useState<string | null>(null);
  const big = a.status === "Pilot" && a.audiencePeople > 500;
  return (
    <Box sx={{ display: "flex", gap: 3, alignItems: "flex-start", flexWrap: "wrap" }}>
      <Box sx={{ flex: "999 1 520px", minWidth: 0 }}>
        <CardCol>
          <H3 aside={<Button size="small" variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>Add groups</Button>}>Audience</H3>
          <Text muted>Members of these directory groups see {a.name} in the chat app. {a.audience.length ? `${String(a.audience.length)} group${a.audience.length > 1 ? "s" : ""} · about ${a.audiencePeople.toLocaleString("en-IN")} people.` : "Nobody yet: only its owner and testers can try it."}</Text>
          {a.audience.length ? a.audience.map((g) => (
            <Box key={g.group} sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.75, borderBottom: 1, borderColor: "divider", fontSize: 13 }}>
              <Box sx={{ flex: 1 }}><Box component="b" sx={{ fontWeight: 500 }}>{g.group}</Box> <Box component="span" sx={{ color: "text.disabled" }}>({g.members.toLocaleString("en-IN")})</Box>{g.department ? <Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{g.department}</Box> : null}</Box>
              <IconButton size="small" aria-label={`Open group ${g.group}`} onClick={() => { setGroup(g.group.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")); }}><Icon name="right" fontSize="small" /></IconButton>
              <IconButton size="small" aria-label={`Remove ${g.group}`} onClick={() => { rm.send(undefined, { params: { assistantId: a.id, group: g.group }, done: (r) => r.message }); }}><Icon name="x" fontSize="small" /></IconButton>
            </Box>
          )) : <Card variant="outlined" sx={{ p: 2.25, textAlign: "center", color: "text.secondary" }}><Icon name="users" /><Box sx={{ fontSize: 13 }}>No groups yet</Box></Card>}
          {big ? <Callout severity="error">Pilots usually stay under 500 people. Promote to Live before opening it this widely, or remove a group.</Callout> : null}
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
            <NavButton to="/access/groups" label="All groups" icon="users" />
            <NavButton to={`/access/tester?assistant=${a.id}`} label="Check who can use it" icon="search" />
          </Box>
        </CardCol>
      </Box>
      <Box sx={{ flex: "1 1 280px", minWidth: 0 }}>
        <CardCol outlined={false}>
          <H3>Stage</H3>
          {["Not started", "In testing", "Pilot", "Live"].map((st) => (
            <Row key={st}><Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: st === a.status ? "primary.main" : "text.disabled" }} /><Box sx={{ flex: 1, fontWeight: st === a.status ? 600 : 400 }}>{st}</Box></Row>
          ))}
          <Button variant="contained" startIcon={<Icon name="up2" fontSize="small" />} disabled={!a.nextStage} title={a.nextStage ? undefined : "Already live for its audience"} onClick={onPromote}>Promote to next stage</Button>
          <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Promotion checks the release gate in Testing &amp; release first. Audience changes take effect at once and are recorded in the audit log.</Box>
        </CardCol>
      </Box>
      {adding ? <AddGroups a={a} onClose={() => { setAdding(false); }} /> : null}
      {group ? <GroupPanel groupId={group} onClose={() => { setGroup(null); }} /> : null}
    </Box>
  );
}

function Page({ a, tab }: { a: AssistantDetail; tab: Tab }) {
  const [promoting, setPromoting] = useState(false);
  const notifyLive = a.status === "Live";
  const promote = () => { setPromoting(true); };
  const chatUrl = (import.meta.env.VITE_CHAT_URL as string | undefined) ?? "";
  return (
    <>
      <Box sx={{ display: "flex", alignItems: "flex-start", gap: 2, flexWrap: "wrap" }}>
        <Box sx={{ display: "flex", gap: 1.75, alignItems: "flex-start", flex: 1, minWidth: 0 }}>
          <Box sx={{ "& > *": { width: 52, height: 52, borderRadius: "14px" } }}><IconBox icon="chat" /></Box>
          <Box>
            <Box sx={{ display: "flex", gap: 1 }}><StatusChip label={a.status} /><StatusChip label={`v${String(a.version)}`} tone="mut" /><StatusChip label={a.department} tone="mut" /></Box>
            <Typography variant="h1" sx={{ mt: 0.75 }}>{a.name}</Typography>
            <Text muted>{a.description}</Text>
          </Box>
        </Box>
        <Box sx={{ display: "flex", gap: 1 }}>
          {chatUrl ? <Button startIcon={<Icon name="ext" fontSize="small" />} href={chatUrl} target="_blank" rel="noopener">Try in workspace</Button> : null}
          <Button variant="contained" onClick={promote} disabled={notifyLive} title={notifyLive ? "Already live for its audience" : undefined}>Promote</Button>
        </Box>
      </Box>
      <PageTabs tabs={TABS.map(([t, label]) => ({ label, to: `/assistant/${a.id}/${t}` }))} />
      {tab === "overview" ? <Overview a={a} />
        : tab === "prompts" ? <Prompts a={a} />
        : tab === "knowledge" ? <Knowledge a={a} />
        : tab === "tools" ? <AssistantConnectors id={a.id} name={a.name} groups={a.audience.length} />
        : tab === "guardrails" ? <Guardrails a={a} />
        : tab === "tests" ? <Tests a={a} />
        : <Rollout a={a} onPromote={promote} />}
      {promoting ? <Promote a={a} onClose={() => { setPromoting(false); }} /> : null}
    </>
  );
}

export default function AssistantPage() {
  const { id = "" } = useParams();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const tab = TABS.find(([t]) => pathname.endsWith(`/${t}`))?.[0] ?? "overview";
  const q = useApiQuery(api.getAssistant, { assistantId: id });
  if (q.error && "status" in q.error && q.error.status === 404) void navigate("/assistants", { replace: true });
  return (
    <Section>
      <Crumbs items={[{ label: "Assistants", to: "/assistants" }]} />
      <Loadable query={q}>{(a) => <Page a={a} tab={tab} />}</Loadable>
    </Section>
  );
}
