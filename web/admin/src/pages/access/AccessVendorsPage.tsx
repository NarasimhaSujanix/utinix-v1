// Users & access › Vendors & partners (/access/vendors).
// Vendor organisations with sponsor, package and end date; a row opens the organisation. Below,
// the access packages. "Add organisation" creates one and opens it to invite people.
// Data: access.listVendors, access.createVendor.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AccessPackage, VendorOrg, VendorsView } from "../../api/types/access";
import type { Column } from "../../components";
import { Icon, Loadable, Modal, PageHeader, PersonAvatar, RowTable, Section, StatGrid, StatusChip, Text, useNotify } from "../../components";

export const vendorStatus = (s: string) => <StatusChip label={s} tone={s === "Active" ? "ok" : s === "Invited" ? "pri" : s === "Suspended" || s === "Ended" ? "mut" : "warn"} />;

/** What a package allows (ticks) and never allows (crosses). */
export function PackageLines({ p }: { p: AccessPackage }) {
  return (
    <>
      {p.can.map((x) => <Box key={x} sx={{ display: "flex", gap: 1, fontSize: 13 }}><Box component="span" sx={{ color: "success.main", display: "inline-flex" }}><Icon name="check" fontSize="small" /></Box>{x}</Box>)}
      {p.cannot.map((x) => <Box key={x} sx={{ display: "flex", gap: 1, fontSize: 13 }}><Box component="span" sx={{ color: "error.main", display: "inline-flex" }}><Icon name="x" fontSize="small" /></Box>{x}</Box>)}
    </>
  );
}

const columns: Column<VendorOrg>[] = [
  { label: "Organisation", width: "26%", render: (v) => <Box><b>{v.name}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{v.kind}</Box></Box> },
  { label: "Contract", width: "18%", render: (v) => <Text>{v.contract}</Text> },
  { label: "Sponsor", width: "14%", render: (v) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={v.sponsor} size={22} />{v.sponsor}</Box> },
  { label: "Access package", width: "15%", render: (v) => <StatusChip label={v.package} tone="sec" /> },
  { label: "People", width: "7%", align: "right", render: (v) => v.people },
  { label: "Ends", width: "10%", render: (v) => <Text>{v.ends}</Text> },
  { label: "Status", width: "10%", render: (v) => vendorStatus(v.status) },
];

function NewVendor({ view, onClose }: { view: VendorsView; onClose: () => void }) {
  const [f, setF] = useState({ name: "", kind: view.kinds[0] ?? "", contract: "", sponsorId: view.sponsors[0]?.id ?? "", package: view.packages[0]?.name ?? "", ends: "", domain: "" });
  const send = useApiSend(api.createVendor);
  const notify = useNotify();
  const navigate = useNavigate();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); };
  const add = () => {
    if (!f.name.trim() || !f.ends) { notify("Add a name and an end date", "info"); return; }
    send.send(f, { done: (r) => r.message, then: (r) => { onClose(); if (r.id) void navigate(`/vendor/${r.id}`); } });
  };
  return (
    <Modal open wide onClose={onClose} title="Add an organisation" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={add}>Add</Button></>}>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label="Organisation name" placeholder="e.g. Smart meter installation agency" value={f.name} onChange={set("name")} />
        <TextField select label="Kind" value={f.kind} onChange={set("kind")}>{view.kinds.map((k) => <MenuItem key={k} value={k}>{k}</MenuItem>)}</TextField>
        <TextField label="Contract, PO or work order" value={f.contract} onChange={set("contract")} />
        <TextField select label="Sponsor" value={f.sponsorId} onChange={set("sponsorId")}>{view.sponsors.map((p) => <MenuItem key={p.id} value={p.id}>{p.name} · {p.department}</MenuItem>)}</TextField>
        <TextField select label="Access package" value={f.package} onChange={set("package")}>{view.packages.map((p) => <MenuItem key={p.name} value={p.name}>{p.name}</MenuItem>)}</TextField>
        <TextField type="date" label="Access ends" value={f.ends} onChange={set("ends")} slotProps={{ inputLabel: { shrink: true } }} helperText="Required, at most 12 months." />
      </Box>
      <TextField label="Email domain" placeholder="@agency.example" value={f.domain} onChange={set("domain")} />
    </Modal>
  );
}

export default function AccessVendorsPage() {
  const q = useApiQuery(api.listVendors);
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Vendors & partners"
        subtitle="People from other organisations who work with you: suppliers, agencies, consultants, auditors. Each organisation has a sponsor, an end date and an access package, and its people sign in to a separate vendor portal."
        actions={
          <>
            <Button startIcon={<Icon name="act" fontSize="small" />} onClick={() => { void navigate("/access/external"); }}>Activity</Button>
            <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} disabled={!q.data} onClick={() => { setAdding(true); }}>Add organisation</Button>
          </>
        }
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <StatGrid stats={v.stats} />
            <RowTable rows={v.items} columns={columns} onRowClick={(o) => { void navigate(`/vendor/${o.id}`); }} rowLabel={(o) => `Open ${o.name}`} />
            <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600, mt: 1 }}>Access packages</Typography>
            <Text muted>What each kind of external organisation gets. Packages never include organisation-wide collections, agents, staff chats or admin roles.</Text>
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { md: "repeat(3, 1fr)" } }}>
              {v.packages.map((p) => (
                <Card key={p.name} variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1 }}>
                  <b>{p.name}</b>
                  <Text muted>{p.who}</Text>
                  <PackageLines p={p} />
                  <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Budget cap {p.budget}</Box>
                </Card>
              ))}
            </Box>
            {adding ? <NewVendor view={v} onClose={() => { setAdding(false); }} /> : null}
          </>
        )}
      </Loadable>
    </Section>
  );
}
