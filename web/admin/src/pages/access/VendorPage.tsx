// A vendor organisation (/vendor/:id and /vendor/:id/{people,access,activity,settings}).
// People (suspend or reactivate), access (package, what is shared, safeguards, limits), activity,
// and settings (sponsor, end access). "Invite people" sends vendor-portal invitations.
// Data: access.getVendor, access.updateVendor and the vendor actions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState, type ReactNode } from "react";
import { Link as RouterLink, useLocation, useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { VendorDetail, VendorPerson } from "../../api/types/access";
import type { Column } from "../../components";
import { Callout, ConfirmDialog, Crumbs, Icon, KeyValues, Loadable, Modal, PageHeader, PageTabs, RowTable, Section, SettingRow, StatusChip, Text, useNotify } from "../../components";
import { PackageLines, vendorStatus } from "./AccessVendorsPage";

type Tab = "people" | "access" | "activity" | "settings";

function H3({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><Typography component="h3" sx={{ fontSize: 16, fontWeight: 600, flex: 1 }}>{children}</Typography>{aside}</Box>;
}

function People({ d }: { d: VendorDetail }) {
  const toggle = useApiSend(api.updateVendorPerson);
  const columns: Column<VendorPerson>[] = [
    { label: "Person", width: "28%", render: (u) => <b>{u.name}</b> },
    { label: "Email or mobile", width: "26%", render: (u) => <Text>{u.contact}</Text> },
    { label: "Last active", width: "13%", render: (u) => <Text>{u.lastActive}</Text> },
    { label: "Second factor", width: "10%", render: (u) => <Box component="span" aria-label={u.mfa ? "Set up" : "Not set up"} sx={{ display: "inline-flex", color: u.mfa ? "success.main" : "warning.main" }}><Icon name={u.mfa ? "check" : "alert"} fontSize="small" /></Box> },
    { label: "Status", width: "11%", render: (u) => vendorStatus(u.status) },
    {
      label: "", width: "12%", align: "right",
      render: (u) => <Button size="small" onClick={() => { toggle.send({ status: u.status === "Suspended" ? "Active" : "Suspended" }, { params: { vendorId: d.org.id, personId: u.id }, done: (r) => r.message }); }}>{u.status === "Suspended" ? "Reactivate" : "Suspend"}</Button>,
    },
  ];
  return <RowTable rows={d.people} columns={columns} empty="No one invited yet." />;
}

function ShareSomething({ d, onClose }: { d: VendorDetail; onClose: () => void }) {
  const [kind, setKind] = useState(d.shareOptions[0]?.kind ?? "");
  const items = d.shareOptions.find((o) => o.kind === kind)?.items ?? [];
  const [item, setItem] = useState(items[0] ?? "");
  const send = useApiSend(api.shareWithVendor);
  return (
    <Modal open onClose={onClose} title={`Share with ${d.org.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ kind, item }, { params: { vendorId: d.org.id }, done: (r) => r.message, then: onClose }); }}>Share</Button></>}>
      <TextField select label="What" value={kind} onChange={(e) => { const k = e.target.value; setKind(k); setItem(d.shareOptions.find((o) => o.kind === k)?.items[0] ?? ""); }}>
        {d.shareOptions.map((o) => <MenuItem key={o.kind} value={o.kind}>{o.kind}</MenuItem>)}
      </TextField>
      <TextField select label="Item" value={item} onChange={(e) => { setItem(e.target.value); }}>
        {items.map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}
      </TextField>
      <Text muted>Confidential collections can’t be shared with vendors. Everything shared follows their access package and safeguards.</Text>
    </Modal>
  );
}

function Access({ d }: { d: VendorDetail }) {
  const update = useApiSend(api.updateVendor);
  const unshare = useApiSend(api.unshareFromVendor);
  const notify = useNotify();
  const [sharing, setSharing] = useState(false);
  const [guards, setGuards] = useState(() => Object.fromEntries(d.safeguards.map((s) => [s.label, s.on])));
  return (
    <Box sx={{ display: "flex", gap: 3, alignItems: "flex-start", flexWrap: "wrap" }}>
      <Box sx={{ flex: "999 1 520px", minWidth: 0, display: "flex", flexDirection: "column", gap: 1.75 }}>
        <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
          <H3 aside={
            <TextField select size="small" value={d.org.package} slotProps={{ htmlInput: { "aria-label": "Access package" } }} onChange={(e) => { update.send({ package: e.target.value }, { params: { vendorId: d.org.id }, done: () => "Package changed · applies at next sign-in" }); }}>
              {d.packages.map((p) => <MenuItem key={p} value={p}>{p}</MenuItem>)}
            </TextField>
          }>Package: {d.org.package}</H3>
          <PackageLines p={d.package} />
        </Card>
        <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
          <H3>Shared with them</H3>
          {d.shared.length ? d.shared.map((s) => (
            <Box key={s.id} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
              <StatusChip label={s.kind} tone="mut" />
              <Box sx={{ flex: 1 }}>{s.item}</Box>
              <IconButton size="small" aria-label={`Stop sharing ${s.item}`} onClick={() => { unshare.send(undefined, { params: { vendorId: d.org.id, shareId: s.id }, done: (r) => r.message }); }}><Icon name="x" fontSize="small" /></IconButton>
            </Box>
          )) : <Text muted>Nothing shared yet.</Text>}
          <Button size="small" variant="text" startIcon={<Icon name="plus" fontSize="small" />} sx={{ alignSelf: "flex-start" }} onClick={() => { setSharing(true); }}>Share something else</Button>
        </Card>
      </Box>
      <Box sx={{ flex: "1 1 320px", minWidth: 0, display: "flex", flexDirection: "column", gap: 1.75 }}>
        <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 0.5 }}>
          <H3>Safeguards</H3>
          {d.safeguards.map((s) => (
            <SettingRow key={s.label} label={s.label}>
              <Switch checked={guards[s.label] ?? false} slotProps={{ input: { "aria-label": s.label } }} onChange={(_, on) => { setGuards({ ...guards, [s.label]: on }); notify(`${s.label} ${on ? "on" : "off"}`); }} />
            </SettingRow>
          ))}
        </Card>
        <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
          <H3>Limits</H3>
          <KeyValues items={d.limits} />
        </Card>
      </Box>
      {sharing ? <ShareSomething d={d} onClose={() => { setSharing(false); }} /> : null}
    </Box>
  );
}

function Activity({ d }: { d: VendorDetail }) {
  const columns: Column<VendorDetail["activity"][number] & { id: string }>[] = [
    { label: "When", width: "14%", render: (r) => <Text>{r.when}</Text> },
    { label: "Person", width: "18%", render: (r) => r.person },
    { label: "What", width: "46%", render: (r) => r.what },
    { label: "Result", width: "22%", render: (r) => <StatusChip label={r.result} tone={r.blocked ? "err" : "ok"} /> },
  ];
  return (
    <>
      <RowTable rows={d.activity.map((r, i) => ({ ...r, id: String(i) }))} columns={columns} />
      <Link component={RouterLink} to="/access/external" sx={{ fontSize: 13 }}>All external activity</Link>
    </>
  );
}

function Settings({ d }: { d: VendorDetail }) {
  const update = useApiSend(api.updateVendor);
  const end = useApiSend(api.endVendorAccess);
  const notify = useNotify();
  const [terms, setTerms] = useState(true);
  const [ending, setEnding] = useState(false);
  return (
    <>
      <Card variant="outlined" sx={{ p: 2.25 }}>
        <SettingRow label="Sponsor" note="Responsible officer; reviews people every quarter">
          <TextField select size="small" value={d.org.sponsorId} slotProps={{ htmlInput: { "aria-label": "Sponsor" } }} onChange={(e) => { update.send({ sponsorId: e.target.value }, { params: { vendorId: d.org.id }, done: () => "Sponsor changed · recorded in the audit log" }); }}>
            {d.sponsors.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
          </TextField>
        </SettingRow>
        <SettingRow label="Contract reference"><Text>{d.org.contract}</Text></SettingRow>
        <SettingRow label="Access ends" note="Every account closes on this date"><Text>{d.org.ends}</Text></SettingRow>
        <SettingRow label="Terms at first sign-in" note="Non-disclosure and acceptable-use terms">
          <Switch checked={terms} slotProps={{ input: { "aria-label": "Terms" } }} onChange={(_, on) => { setTerms(on); notify(`Terms ${on ? "on" : "off"}`); }} />
        </SettingRow>
        <SettingRow label="Email domains allowed"><Text>{d.domain}</Text></SettingRow>
      </Card>
      <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1, borderColor: "error.light" }}>
        <H3>End access now</H3>
        <Text muted>Signs everyone from this organisation out and closes their accounts. Their activity is kept for audit.</Text>
        <Button color="error" variant="contained" sx={{ alignSelf: "flex-start" }} disabled={d.org.status === "Ended"} onClick={() => { setEnding(true); }}>End access</Button>
      </Card>
      <ConfirmDialog
        open={ending}
        title={`End access for ${d.org.name}?`}
        text={`Everyone from ${d.org.name} is signed out and their accounts are closed. Their activity is kept for audit.`}
        confirm="End access"
        danger
        pending={end.pending}
        onClose={() => { setEnding(false); }}
        onConfirm={() => { end.send({}, { params: { vendorId: d.org.id }, done: (r) => r.message, then: () => { setEnding(false); } }); }}
      />
    </>
  );
}

function Invite({ d, onClose }: { d: VendorDetail; onClose: () => void }) {
  const [contacts, setContacts] = useState("");
  const [ends, setEnds] = useState("");
  const send = useApiSend(api.inviteVendorPeople);
  const notify = useNotify();
  const go = () => {
    const list = contacts.split(/\n+/).map((x) => x.trim()).filter(Boolean);
    if (!list.length) { notify("Add at least one email or mobile", "info"); return; }
    send.send({ contacts: list, ends }, { params: { vendorId: d.org.id }, done: (r) => r.message, then: onClose });
  };
  return (
    <Modal open onClose={onClose} title={`Invite people from ${d.org.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={go}>Send invitations</Button></>}>
      <TextField label="Emails or mobile numbers" multiline minRows={3} placeholder="One per line. Emails must be on the organisation’s domain." value={contacts} onChange={(e) => { setContacts(e.target.value); }} />
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField type="date" label="Access ends" value={ends} onChange={(e) => { setEnds(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} helperText={`No later than ${d.org.ends}.`} />
        <TextField select label="Package" value={d.org.package} disabled><MenuItem value={d.org.package}>{d.org.package}</MenuItem></TextField>
      </Box>
      <Callout>They get a link to the vendor portal, accept the terms, and set up a second factor. {d.org.sponsor} is told.</Callout>
    </Modal>
  );
}

function Org({ d, tab }: { d: VendorDetail; tab: Tab }) {
  const [inviting, setInviting] = useState(false);
  const o = d.org;
  return (
    <>
      <PageHeader
        title={o.name}
        subtitle={`${o.kind} · ${o.contract} · sponsor ${o.sponsor} · ends ${o.ends}`}
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setInviting(true); }}>Invite people</Button>}
      />
      <Box sx={{ display: "flex", gap: 1 }}>{vendorStatus(o.status)}<StatusChip label={o.package} tone="sec" /></Box>
      <PageTabs tabs={[
        { label: "People", to: `/vendor/${o.id}/people`, badge: String(d.people.length) },
        { label: "Access", to: `/vendor/${o.id}/access` },
        { label: "Activity", to: `/vendor/${o.id}/activity` },
        { label: "Settings", to: `/vendor/${o.id}/settings` },
      ]} />
      {tab === "people" ? <People d={d} /> : tab === "access" ? <Access d={d} /> : tab === "activity" ? <Activity d={d} /> : <Settings d={d} />}
      {inviting ? <Invite d={d} onClose={() => { setInviting(false); }} /> : null}
    </>
  );
}

export default function VendorPage() {
  const { id = "" } = useParams();
  const { pathname } = useLocation();
  const tab = (["access", "activity", "settings"] as const).find((t) => pathname.endsWith(`/${t}`)) ?? "people";
  const q = useApiQuery(api.getVendor, { vendorId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/users" }, { label: "Vendors & partners", to: "/access/vendors" }]} />
      <Loadable query={q}>{(d) => <Org d={d} tab={tab} />}</Loadable>
    </Section>
  );
}
