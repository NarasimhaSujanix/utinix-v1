// Users & access › Create & onboard (/access/create).
// A five-step wizard for a local account (who, details, access, sign-in, review). Creating it
// opens the person's page with the activation link.
// Data: access.getCreateOptions, access.createLocalUser, access.importUsers.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState, type ReactNode } from "react";
import { Link as RouterLink, useNavigate } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { CreateOptions, LocalUserCreate } from "../../api/types/access";
import { FilterField, Hint, Icon, KeyValues, Label, Loadable, PageHeader, Section, StatusChip, Text, ToggleChip, useNotify } from "../../components";
import { ImportUsers } from "./userDialogs";

const STEPS = ["Who", "Details", "Access", "Sign-in", "Review"];
const blank = (o: CreateOptions): LocalUserCreate => ({
  kind: "contract", name: "", email: "", mobile: "", empId: "", department: "Commercial", office: "Division 4", agency: "",
  sponsorId: o.sponsors.some((p) => p.id === "u7") ? "u7" : o.sponsors[0]?.id ?? "", template: "Contract staff", groups: ["Commercial-Div4"],
  method: o.methods[0]?.label ?? "", expires: "2027-03-31", network: o.networks[0] ?? "", sendBy: o.sendBy[0] ?? "",
});

function Choice({ on, onPick, title, note, name }: { on: boolean; onPick: () => void; title: string; note: string; name: string }) {
  return (
    <Card component="label" variant="outlined" sx={{ display: "flex", alignItems: "flex-start", gap: 1, p: 1.5, cursor: "pointer", borderWidth: on ? 2 : 1, borderColor: on ? "primary.main" : "divider" }}>
      <Radio size="small" checked={on} onChange={onPick} name={name} sx={{ p: 0.25 }} />
      <Box><Box component="b" sx={{ display: "block", fontSize: 14 }}>{title}</Box><Text muted>{note}</Text></Box>
    </Card>
  );
}

function Wizard({ o }: { o: CreateOptions }) {
  const [w, setW] = useState<LocalUserCreate>(() => blank(o));
  const [step, setStep] = useState(0);
  const [filter, setFilter] = useState("");
  const create = useApiSend(api.createLocalUser);
  const notify = useNotify();
  const navigate = useNavigate();
  const set = <K extends keyof LocalUserCreate>(k: K, v: LocalUserCreate[K]) => { setW((cur) => ({ ...cur, [k]: v })); };
  const staff = w.kind === "staff";
  const kind = o.kinds.find((k) => k.id === w.kind);
  const sponsor = o.sponsors.find((p) => p.id === w.sponsorId)?.name ?? "";
  const canUse = o.audiences.filter((a) => a.groups.some((g) => w.groups.includes(g))).map((a) => a.assistant);

  const next = () => {
    if (step === 1) {
      if (!w.name.trim()) { notify("Enter their name", "info"); return; }
      if (!/\S+@\S+\.\S+/.test(w.email) && !/\d{10}/.test(w.mobile.replace(/\D/g, ""))) { notify("Enter an email or a 10-digit mobile number", "info"); return; }
    }
    if (step === 3 && !staff && !w.expires) { notify("Set an end date for this account", "info"); return; }
    setStep(step + 1);
  };
  const pickKind = (k: LocalUserCreate["kind"]) => {
    setW((cur) => ({ ...cur, kind: k, template: k === "consultant" ? "Consultant – read only" : k === "contract" ? "Contract staff" : o.templates[0] ?? cur.template }));
  };
  const field = (label: string, k: "name" | "email" | "mobile" | "empId" | "agency", extra: { placeholder?: string; helperText?: string } = {}) => (
    <TextField label={label} value={w[k]} onChange={(e) => { set(k, e.target.value); }} {...extra} />
  );
  const pick = (label: string, k: "department" | "office" | "sponsorId" | "template" | "network" | "sendBy", options: { value: string; label: string }[], helperText?: string) => (
    <TextField select label={label} value={w[k]} onChange={(e) => { set(k, e.target.value); }} {...(helperText ? { helperText } : {})}>
      {options.map((x) => <MenuItem key={x.value} value={x.value}>{x.label}</MenuItem>)}
    </TextField>
  );
  const plain = (xs: string[]) => xs.map((x) => ({ value: x, label: x }));
  const f = filter.trim().toLowerCase();

  let body: ReactNode;
  if (step === 0) {
    body = (
      <>
        <Text muted>Most staff arrive automatically from the directory. Create a local account only for people who have no office account. Vendor companies and consumers are set up under <Link component={RouterLink} to="/access/vendors">External users</Link>.</Text>
        {o.kinds.map((k) => <Choice key={k.id} name="kind" on={w.kind === k.id} onPick={() => { pickKind(k.id); }} title={k.label} note={k.note} />)}
      </>
    );
  } else if (step === 1) {
    body = (
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        {field("Full name", "name", { placeholder: "As on their ID" })}
        {field("Email", "email", { placeholder: "Personal or agency email" })}
        {field("Mobile number", "mobile", { placeholder: "+91", helperText: "Used for one-time codes and account recovery." })}
        {field(staff ? "Employee ID" : "Contract or engagement ID", "empId")}
        {pick("Department", "department", plain(o.departments))}
        {pick("Office", "office", plain(o.offices))}
        {staff ? null : field("Agency or organisation", "agency", { placeholder: "e.g. Meter reading agency" })}
        {pick(staff ? "Manager" : "Sponsor (responsible officer)", "sponsorId", o.sponsors.map((p) => ({ value: p.id, label: `${p.name} · ${p.department}` })), staff ? undefined : "Confirms every quarter that the account is still needed.")}
      </Box>
    );
  } else if (step === 2) {
    body = (
      <>
        {pick("Access template", "template", plain(o.templates), "Templates set how far up and across the organisation they can see. Contract templates never include confidential documents or agents.")}
        <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
          <Label>Groups</Label>
          <FilterField value={filter} onChange={setFilter} placeholder="Filter groups or departments" />
          <Box sx={{ maxHeight: 260, overflow: "auto", border: 1, borderColor: "divider", borderRadius: "10px", p: 1.25, display: "flex", flexDirection: "column", gap: 0.75 }}>
            {o.groupsByDepartment.filter((d) => !f || `${d.department} ${d.groups.join(" ")}`.toLowerCase().includes(f)).map((d) => (
              <Box key={d.department} sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 0.75 }}>
                <Box component="span" sx={{ width: 120, fontSize: 12, color: "text.secondary" }}>{d.department}</Box>
                {d.groups.map((g) => <ToggleChip key={g} on={w.groups.includes(g)} onClick={() => { set("groups", w.groups.includes(g) ? w.groups.filter((x) => x !== g) : [...w.groups, g]); }}>{g}</ToggleChip>)}
              </Box>
            ))}
          </Box>
          <Hint>Admin groups can’t be given to local accounts.</Hint>
        </Box>
        <Card variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1.25 }}>
          <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>They will be able to use</Typography>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
            {canUse.length ? canUse.map((a) => <StatusChip key={a} label={a} tone="sec" />) : <Text muted>None yet: add one of their groups to an assistant’s rollout audience.</Text>}
          </Box>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.75, fontSize: 13 }}>
            <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}><Icon name="check" fontSize="small" />Chat and file upload</Box>
            {["Agents", "Confidential documents", "Admin roles"].map((x) => <Box key={x} sx={{ display: "flex", alignItems: "center", gap: 0.5, color: "error.main" }}><Icon name="x" fontSize="small" />{x}</Box>)}
          </Box>
        </Card>
      </>
    );
  } else if (step === 3) {
    body = (
      <>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
          <Label>How they sign in</Label>
          {o.methods.map((m) => <Choice key={m.label} name="method" on={w.method === m.label} onPick={() => { set("method", m.label); }} title={m.label} note={m.note} />)}
        </Box>
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr 1fr" } }}>
          <TextField type="date" label="Account ends" value={w.expires} onChange={(e) => { set("expires", e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} helperText={staff ? "Optional for staff." : "Required. Up to the contract end date."} />
          {pick("Can sign in from", "network", plain(o.networks))}
          {pick("Send the activation link by", "sendBy", plain(o.sendBy))}
        </Box>
      </>
    );
  } else {
    body = (
      <>
        <Card variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1.25 }}>
          <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>{w.name || "New user"}</Typography>
          <KeyValues items={[
            { label: "Type", value: kind?.label ?? "" },
            { label: "Email · mobile", value: `${w.email || "—"} · ${w.mobile || "—"}` },
            { label: "ID", value: w.empId || "—" },
            { label: "Department · office", value: `${w.department} · ${w.office}` },
            ...(staff ? [] : [{ label: "Organisation", value: w.agency || "—" }]),
            { label: staff ? "Manager" : "Sponsor", value: sponsor },
            { label: "Access", value: `${w.template} · ${w.groups.join(", ")}` },
            { label: "Sign-in", value: `${w.method} · ${w.network}` },
            { label: "Account ends", value: w.expires || "No end date" },
          ]} />
        </Card>
        <Card variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1 }}>
          <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>What happens next</Typography>
          <Box component="ol" sx={{ m: 0, pl: 2.5, display: "flex", flexDirection: "column", gap: 0.75, fontSize: 13 }}>
            <li>The account is created as <b>Invited</b>. Nothing can be used until it is activated.</li>
            <li>An activation link valid for 72 hours goes by {w.sendBy.toLowerCase()}.</li>
            <li>At first sign-in they accept the acceptable-use terms, set {w.method.includes("PIN") ? "a PIN" : "a password and their second factor"}.</li>
            <li>{staff ? "When their directory account appears, Utinix links the two." : `${sponsor} confirms each quarter that the account is still needed. It is closed automatically on ${w.expires}.`}</li>
          </Box>
        </Card>
      </>
    );
  }

  return (
    <>
      <Box component="ol" sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, listStyle: "none", m: 0, p: 0 }}>
        {STEPS.map((s, i) => (
          <li key={s}>
            <Box component="span" sx={{ opacity: i > step + 1 ? 0.5 : 1, pointerEvents: i > step + 1 ? "none" : undefined }}>
              <ToggleChip on={i === step} onClick={() => { if (i <= step + 1) setStep(i); }}>
                {i < step ? <Icon name="check" fontSize="small" /> : <b>{i + 1}</b>} {s}
              </ToggleChip>
            </Box>
          </li>
        ))}
      </Box>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.75 }}>{body}</Card>
      <Box sx={{ display: "flex", alignItems: "center" }}>
        {step ? <Button startIcon={<Icon name="left" fontSize="small" />} onClick={() => { setStep(step - 1); }}>Back</Button> : null}
        <Box sx={{ flex: 1 }} />
        {step < 4 ? (
          <Button variant="contained" onClick={next}>Next: {STEPS[step + 1]}</Button>
        ) : (
          <Button variant="contained" startIcon={<Icon name="check" fontSize="small" />} loading={create.pending} onClick={() => { create.send(w, { then: (a) => { void navigate(`/user/${a.userId}`, { state: { activation: a } }); } }); }}>Create and send activation</Button>
        )}
      </Box>
    </>
  );
}

export default function AccessCreatePage() {
  const q = useApiQuery(api.getCreateOptions);
  const [importing, setImporting] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Create & onboard"
        subtitle="Add a person who has no directory or SSO account. They get a Utinix account managed here."
        actions={<Button startIcon={<Icon name="upload" fontSize="small" />} onClick={() => { setImporting(true); }}>Import many from CSV</Button>}
      />
      <Loadable query={q}>{(o) => <Wizard o={o} />}</Loadable>
      {importing ? <ImportUsers onClose={() => { setImporting(false); }} /> : null}
    </Section>
  );
}
