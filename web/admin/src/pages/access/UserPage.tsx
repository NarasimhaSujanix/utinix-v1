// A person (/user/:id and /user/:id/{overview,access,signin,activity,history}).
// Header actions: sign out everywhere, suspend or reactivate, extend (local accounts). Tabs:
// profile and role, effective access (and why), sign-in and devices, activity, history.
// Data: access.getUser, access.updateUser, access.getEffectiveAccess and the user actions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState, type ReactNode } from "react";
import { Link as RouterLink, useLocation, useNavigate, useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { Activation, EffectiveAccess, UserDetail } from "../../api/types/access";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, Crumbs, Icon, KeyValues, Loadable, Modal, PageHeader, PageTabs, PersonAvatar, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";
import { sourceChip } from "./AccessUsersPage";
import { GroupPanel } from "./GroupPanel";
import { PersonConnectorsSection } from "./PeopleConnectors";
import { ActivationSent } from "./userDialogs";

type Tab = "overview" | "access" | "signin" | "activity" | "history";
const TABS: [Tab, string][] = [["overview", "Overview"], ["access", "Effective access"], ["signin", "Sign-in & devices"], ["activity", "Activity"], ["history", "History"]];

function H3({ children }: { children: ReactNode }) {
  return <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>{children}</Typography>;
}

function Overview({ u, onGroup }: { u: UserDetail; onGroup: (id: string) => void }) {
  const update = useApiSend(api.updateUser);
  const groups = u.groups.length ? u.groups.map((g, i) => <span key={g.id}>{i ? ", " : ""}<Link component="button" type="button" onClick={() => { onGroup(g.id); }} sx={{ verticalAlign: "baseline", fontSize: 14 }}>{g.name}</Link></span>) : "—";
  const items = [
    { label: "Email", value: u.email },
    { label: "Department", value: u.department },
    { label: "Office", value: u.office },
    { label: "Grade", value: u.grade },
    { label: "Groups", value: groups },
    ...(u.local
      ? [{ label: "Employee / contract ID", value: u.local.empId }, { label: "Organisation", value: u.local.agency }, { label: "Sponsor", value: u.local.sponsor }, { label: "Account ends", value: u.local.expires }]
      : [{ label: "Manager", value: u.manager ?? "—" }]),
  ];
  return (
    <Box sx={{ display: "flex", gap: 3, alignItems: "flex-start", flexWrap: "wrap" }}>
      <Box sx={{ flex: "999 1 520px", minWidth: 0, display: "flex", flexDirection: "column", gap: 1.75 }}>
        <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.5 }}>
          <H3>Profile</H3>
          <KeyValues items={items} />
          {u.local
            ? <Callout>Local account, managed here. If this person later gets a directory account with the same email or ID, Utinix links the two and keeps their history.</Callout>
            : <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Profile fields come from the directory and can only be changed there.</Box>}
        </Card>
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(3, 1fr)" }}>
          {u.stats.map((s) => <Card key={s.label} sx={{ p: 2 }}><Text muted>{s.label}</Text><Box sx={{ fontSize: 22, fontWeight: 600 }}>{s.value}</Box></Card>)}
        </Box>
      </Box>
      <Box sx={{ flex: "1 1 320px", minWidth: 0, display: "flex", flexDirection: "column", gap: 1.75 }}>
        <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
          <H3>Role</H3>
          <TextField select size="small" value={u.role} slotProps={{ htmlInput: { "aria-label": "Admin role" } }} onChange={(e) => { update.send({ role: e.target.value }, { params: { userId: u.id }, done: () => "Role changed · recorded in the audit log" }); }}>
            {u.roles.map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}
          </TextField>
        </Card>
        <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
          <H3>Owns</H3>
          {u.owns.length ? u.owns.map((x) => <Box key={x} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><Icon name="key" fontSize="small" />{x}</Box>) : <Text muted>Nothing.</Text>}
        </Card>
      </Box>
    </Box>
  );
}

interface AccessLine { id: string; what: ReactNode; on: boolean; label: string; why: string }
const why = (v: string[]) => v.map((x) => (/^All staff|Named/.test(x) ? x : `Group ${x}`)).join(", ");

function AccessTab({ u, onGroup }: { u: UserDetail; onGroup: (id: string) => void }) {
  const q = useApiQuery(api.getEffectiveAccess, { userId: u.id });
  const navigate = useNavigate();
  const kind = (name: string, k: string) => <>{name} <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{k}</Box></>;
  const lines = (e: EffectiveAccess): AccessLine[] => [
    ...e.assistants.map((x) => ({ id: `a-${x.id}`, what: kind(x.name, "assistant"), on: true, label: "Can use", why: `${why(x.via)} → rollout audience` })),
    ...e.features.map((f) => ({ id: `f-${f.name}`, what: f.name, on: f.on, label: f.on ? "Allowed" : "Not allowed", why: f.on ? `Feature permissions · ${why(f.via)}` : "None of their groups allow it" })),
    ...e.models.map((f) => ({ id: `m-${f.name}`, what: kind(f.name, "model"), on: f.on, label: f.on ? "Allowed" : "Not allowed", why: f.on ? `Model access · ${why(f.via)}` : "None of their groups allow it" })),
    ...e.collections.map((c) => ({ id: `c-${c.name}`, what: kind(c.name, "collection"), on: c.on, label: c.on ? (c.confidential ? "Can search (confidential)" : "Can search") : "Not permitted", why: c.on ? `Document permissions · ${why(c.via)}` : c.confidential ? "Confidential: named groups and people only" : "Not shared with their groups" })),
    ...e.roles.map((r) => ({ id: `r-${r.role}-${r.scope}`, what: kind(r.role, "admin role"), on: true, label: "Assigned", why: `${r.scope} · expires ${r.expires}` })),
  ];
  const columns: Column<AccessLine>[] = [
    { label: "What", width: "32%", render: (l) => l.what },
    { label: "Access", width: "20%", render: (l) => <StatusChip label={l.label} tone={l.on ? "ok" : "mut"} /> },
    { label: "Because of", width: "48%", render: (l) => <Text>{l.why}</Text> },
  ];
  return (
    <Loadable query={q}>
      {(e) => (
        <>
          <Text muted>
            Everything {u.name.split(" ")[0]} can use right now, and why. Worked out from{" "}
            {e.groups.length ? <>the groups {u.groups.map((g, i) => <span key={g.id}>{i ? ", " : ""}<Link component="button" type="button" onClick={() => { onGroup(g.id); }} sx={{ verticalAlign: "baseline" }}>{g.name}</Link></span>)}</> : "no groups"},{" "}
            {e.templates.length ? `the access template${e.templates.length > 1 ? "s" : ""} ${e.templates.join(", ")}` : "no template"}, feature permissions, document permissions and the rollout audience of each assistant.
          </Text>
          <StatGrid stats={[
            { label: "Assistants", value: String(e.assistants.length), tone: "pri", icon: "chat" },
            { label: "Features", value: `${String(e.features.filter((f) => f.on).length)} of ${String(e.features.length)}`, tone: "sec", icon: "sliders" },
            { label: "Collections", value: `${String(e.collections.filter((c) => c.on).length)} of ${String(e.collections.length)}`, tone: "ok", icon: "lock" },
            { label: "Admin roles", value: String(e.roles.length), tone: "warn", icon: "key" },
          ]} />
          <RowTable rows={lines(e)} columns={columns} />
          <PersonConnectorsSection userId={u.id} name={u.name} />
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
            <Button size="small" startIcon={<Icon name="search" fontSize="small" />} onClick={() => { void navigate(`/access/tester?user=${u.id}`); }}>Open in permission tester</Button>
            <Button size="small" startIcon={<Icon name="sliders" fontSize="small" />} component={RouterLink} to="/access/features">Feature permissions</Button>
            <Button size="small" startIcon={<Icon name="lock" fontSize="small" />} component={RouterLink} to="/access/documents">Document permissions</Button>
          </Box>
        </>
      )}
    </Loadable>
  );
}

function SignInTab({ u, onActivation }: { u: UserDetail; onActivation: (a: Activation) => void }) {
  const reset = useApiSend(api.sendPasswordReset);
  const factor = useApiSend(api.resetSecondFactor);
  const resend = useApiSend(api.resendActivation);
  const end = useApiSend(api.endDeviceSession);
  const p = { params: { userId: u.id } };
  return (
    <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { md: "1fr 1fr" }, alignItems: "start" }}>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.5 }}>
        <H3>How they sign in</H3>
        <KeyValues items={[
          { label: "Method", value: u.signIn.method },
          { label: "Second factor", value: u.mfa ? "Set up" : <Box component="span" sx={{ color: "error.main" }}>Not set up</Box> },
          { label: "Last sign-in", value: u.signIn.lastSignIn },
          { label: "Failed attempts (7 days)", value: String(u.signIn.failed) },
        ]} />
        {u.local ? (
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
            <Button size="small" onClick={() => { reset.send({}, { ...p, done: (r) => r.message }); }}>Send password reset</Button>
            <Button size="small" onClick={() => { factor.send({}, { ...p, done: (r) => r.message }); }}>Reset second factor</Button>
            <Button size="small" onClick={() => { resend.send({}, { ...p, then: onActivation }); }}>Resend activation</Button>
          </Box>
        ) : <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Password and second factor are managed in the directory.</Box>}
      </Card>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
        <H3>Devices</H3>
        {u.devices.map((d) => (
          <Box key={d.id} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
            <Icon name="server" fontSize="small" />
            <Box sx={{ flex: 1 }}><b>{d.name}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{d.kind}</Box></Box>
            <Text muted>{d.when}</Text>
            <Button size="small" onClick={() => { end.send({}, { params: { userId: u.id, deviceId: d.id }, done: (r) => r.message }); }}>End</Button>
          </Box>
        ))}
      </Card>
    </Box>
  );
}

function Extend({ u, onClose }: { u: UserDetail; onClose: () => void }) {
  const [ends, setEnds] = useState("");
  const [reason, setReason] = useState("");
  const send = useApiSend(api.requestExtension);
  return (
    <Modal open onClose={onClose} title={`Extend ${u.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ ends, reason }, { params: { userId: u.id }, done: (r) => r.message, then: onClose }); }}>Request extension</Button></>}>
      <TextField type="date" label="New end date" value={ends} onChange={(e) => { setEnds(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
      <TextField label="Reason" placeholder="e.g. Contract renewed till March 2028, order no." value={reason} onChange={(e) => { setReason(e.target.value); }} />
      <Text muted>{u.local?.sponsor} (sponsor) is asked to confirm.</Text>
    </Modal>
  );
}

function Person({ u, tab }: { u: UserDetail; tab: Tab }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [activation, setActivation] = useState<Activation | null>((location.state as { activation?: Activation } | null)?.activation ?? null);
  const [suspending, setSuspending] = useState(false);
  const [extending, setExtending] = useState(false);
  const [group, setGroup] = useState<string | null>(null);
  const signOut = useApiSend(api.signOutEverywhere);
  const update = useApiSend(api.updateUser);
  const suspended = u.status === "Suspended";
  const actRows: Column<UserDetail["activity"][number] & { id: string }>[] = [
    { label: "When", width: "16%", render: (r) => <Text>{r.when}</Text> },
    { label: "What", width: "44%", render: (r) => r.what },
    { label: "Where", width: "22%", render: (r) => <Text>{r.where}</Text> },
    { label: "Result", width: "18%", render: (r) => <StatusChip label={r.result} tone={r.blocked ? "err" : "ok"} /> },
  ];
  const histRows: Column<UserDetail["history"][number] & { id: string }>[] = [
    { label: "When", width: "18%", render: (r) => <Text>{r.when}</Text> },
    { label: "Change", width: "50%", render: (r) => r.change },
    { label: "By", width: "32%", render: (r) => <Text>{r.by}</Text> },
  ];
  return (
    <>
      <PageHeader
        title={u.name}
        subtitle={`${u.email} · ${u.department} · ${u.office}`}
        actions={
          <>
            <Button onClick={() => { signOut.send({}, { params: { userId: u.id }, done: (r) => r.message }); }}>Sign out everywhere</Button>
            <Button color={suspended ? "inherit" : "error"} onClick={() => { setSuspending(true); }}>{suspended ? "Reactivate" : "Suspend"}</Button>
            {u.local ? <Button onClick={() => { setExtending(true); }}>Extend account</Button> : null}
          </>
        }
      />
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
        <PersonAvatar name={u.name} size={44} />
        <StatusChip label={u.status} />
        {sourceChip(u)}
        <StatusChip label={u.mfa ? "Second factor on" : "No second factor"} tone={u.mfa ? "ok" : "warn"} />
        <StatusChip label={u.role} tone="mut" />
      </Box>
      <PageTabs tabs={TABS.map(([t, label]) => ({ label, to: `/user/${u.id}/${t}` }))} />
      {tab === "overview" ? <Overview u={u} onGroup={setGroup} />
        : tab === "access" ? <AccessTab u={u} onGroup={setGroup} />
        : tab === "signin" ? <SignInTab u={u} onActivation={setActivation} />
        : tab === "activity" ? <RowTable rows={u.activity.map((r, i) => ({ ...r, id: String(i) }))} columns={actRows} />
        : <RowTable rows={u.history.map((r, i) => ({ ...r, id: String(i) }))} columns={histRows} />}
      <ConfirmDialog
        open={suspending}
        title={suspended ? "Reactivate user?" : "Suspend user?"}
        text={suspended ? `${u.name} can sign in again.` : `${u.name} is signed out everywhere and can’t use Utinix until reactivated. Their history is kept for audit.`}
        confirm={suspended ? "Reactivate" : "Suspend"}
        danger={!suspended}
        pending={update.pending}
        onClose={() => { setSuspending(false); }}
        onConfirm={() => { update.send({ status: suspended ? "Active" : "Suspended" }, { params: { userId: u.id }, done: () => (suspended ? "Reactivated" : "Suspended"), then: () => { setSuspending(false); } }); }}
      />
      {extending ? <Extend u={u} onClose={() => { setExtending(false); }} /> : null}
      {activation ? <ActivationSent a={activation} onClose={() => { setActivation(null); void navigate(location.pathname, { replace: true, state: null }); }} /> : null}
      {group ? <GroupPanel groupId={group} onClose={() => { setGroup(null); }} /> : null}
    </>
  );
}

export default function UserPage() {
  const { id = "", tab } = useParams();
  const { pathname } = useLocation();
  const t = (TABS.find(([k]) => pathname.endsWith(`/${k}`))?.[0] ?? (tab as Tab | undefined) ?? "overview");
  const q = useApiQuery(api.getUser, { userId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/users" }, { label: "Users", to: "/access/users" }]} />
      <Loadable query={q}>{(u) => <Person u={u} tab={t} />}</Loadable>
    </Section>
  );
}
