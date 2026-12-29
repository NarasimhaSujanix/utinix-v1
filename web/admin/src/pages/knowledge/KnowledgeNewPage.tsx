// Knowledge › New collection (/knowledge/new).
// Six steps: Basics, Sources, What to include, Access, Reading & refresh, Review. A synced source
// is tested before it can be added; uploads are added by hand. Create starts the first read and
// opens the collection, where its progress shows.
// Data: knowledge.getCollectionWizard, testCollectionSource, connectGoogleDrive, createCollection.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { CollectionCreate, CollectionWizard, NewSource, SourceKind } from "../../api/types/knowledge";
import { Callout, Columns, Icon, KeyValues, Loadable, PageHeader, Panel, Section, SettingRow, StatGrid, StatusChip, Text, useNotify } from "../../components";
import { ConnectDrive, DropFiles, SourceIcon } from "./collectionParts";

const STEPS = ["Basics", "Sources", "What to include", "Access", "Reading & refresh", "Review"];
const ACCESS = [
  ["Mirror source", "Mirror the source’s permissions", "Recommended. A person sees a passage only if they could open the original file in SharePoint, Drive, the file share or e-Office. Checked again at answer time."],
  ["Groups", "Everyone in chosen groups", "For uploads and web pages, which have no permissions of their own."],
  ["Named people", "Only named people", "For board papers and other restricted material."],
] as const;

interface Draft extends CollectionCreate { after: string }
const start = (w: CollectionWizard): Draft => ({
  name: "", description: "", department: "Commercial", ownerId: w.owners[0]?.id ?? "u1", sources: [], uploads: [], fileTypes: ["PDF", "Word", "Excel", "Scans"],
  exclude: "*draft*, */Archive/*, ~$*", after: "", access: "Mirror source", groups: ["Commercial-CO"], sensitivity: "Internal", pii: w.piiRules[0] ?? "",
  ownerUploads: true, profile: w.profiles[0] ?? "", effectiveFrom: w.effectiveFrom[0] ?? "", schedule: w.schedules[0] ?? "",
});

const sel = (label: string, value: string, options: string[], on: (v: string) => void) => (
  <TextField select label={label} value={value} onChange={(e) => { on(e.target.value); }}>{options.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
);

/** The form for one source type: where to read from, a test, then Add. */
function SourceForm({ kind, w, d, set, onDone }: { kind: SourceKind; w: CollectionWizard; d: Draft; set: (d: Draft) => void; onDone: () => void }) {
  const t = w.sourceTypes.find((x) => x.kind === kind);
  const [site, setSite] = useState(w.sharepointSites[0] ?? "");
  const [lib, setLib] = useState(w.sharepointLibraries[0] ?? "");
  const [drive, setDrive] = useState(w.driveFolders[0] ?? "");
  const [share, setShare] = useState("\\\\fs01\\commercial\\circulars");
  const [cat, setCat] = useState(w.eofficeCategories[0] ?? "");
  const [web, setWeb] = useState("https://commission.example.gov.in/orders");
  const [tested, setTested] = useState<{ message: string; files: number } | null>(null);
  const [connecting, setConnecting] = useState(false);
  const test = useApiSend(api.testCollectionSource);
  const path = kind === "sharepoint" ? `${site.split(" (")[0] ?? site} › ${lib}` : kind === "gdrive" ? drive : kind === "share" ? share : kind === "eoffice" ? cat : web;
  const add = () => {
    const s: NewSource = { kind, path, files: tested?.files ?? 0 };
    set({ ...d, sources: [...d.sources.filter((x) => !(x.kind === kind && x.path === path)), s] });
    onDone();
  };
  let body;
  if (kind === "upload") {
    body = (
      <>
        <DropFiles onFiles={(n) => { set({ ...d, uploads: [...d.uploads, ...n] }); }} note="PDF, Word, Excel, PowerPoint, scans · up to 200 MB each" />
        {d.uploads.length ? <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>{d.uploads.map((n) => <Chip key={n} size="small" icon={<Icon name="file" sx={{ fontSize: 14 }} />} label={n} />)}</Box>
          : <Button size="small" sx={{ alignSelf: "flex-start" }} onClick={() => { set({ ...d, uploads: [...d.uploads, ...w.sampleFiles] }); }}>Use sample files</Button>}
        <Text muted>The owner and editors can upload more later, from here or from the workspace.</Text>
        <Box><Button variant="contained" onClick={onDone}>Done</Button></Box>
      </>
    );
  } else if (kind === "gdrive" && t?.connector === "Not connected") {
    body = (
      <>
        <Callout severity="error"><b>Google Drive isn’t connected yet.</b> An admin connects it once for the organisation; then any collection can pick folders from it.</Callout>
        <Box><Button variant="contained" startIcon={<Icon name="plug" fontSize="small" />} onClick={() => { setConnecting(true); }}>Connect Google Drive</Button></Box>
        {connecting ? <ConnectDrive onClose={() => { setConnecting(false); }} /> : null}
      </>
    );
  } else {
    body = (
      <>
        {kind === "sharepoint" ? <><Text muted>SharePoint Online connector · app-only, read-only access to selected sites.</Text><Columns cols={2}>{sel("Site", site, w.sharepointSites, setSite)}{sel("Library", lib, w.sharepointLibraries, setLib)}</Columns>
          <FormControlLabel control={<Checkbox size="small" defaultChecked />} label="Include subfolders" />
          <FormControlLabel control={<Checkbox size="small" defaultChecked />} label="Keep SharePoint permissions (site groups mapped to Entra ID groups)" /></> : null}
        {kind === "gdrive" ? <><Text muted>Google Drive connector · service account, read-only.</Text>{sel("Shared drive", drive, w.driveFolders, setDrive)}
          <FormControlLabel control={<Checkbox size="small" defaultChecked />} label="Keep Drive sharing (users and groups mapped by email)" /></> : null}
        {kind === "share" ? <><Text muted>Windows file shares connector · runs from the Utinix server inside your network, as svc-utinix-read.</Text><TextField label="Path" value={share} onChange={(e) => { setShare(e.target.value); }} />
          <FormControlLabel control={<Checkbox size="small" defaultChecked />} label="Keep folder permissions (NTFS groups mapped to Active Directory)" /></> : null}
        {kind === "eoffice" ? <><Text muted>NIC e-Office connector · reads as each user, so file movement rules apply.</Text>{sel("File category", cat, w.eofficeCategories, setCat)}</> : null}
        {kind === "web" ? <TextField label="Pages or sitemaps" multiline minRows={2} value={web} onChange={(e) => { setWeb(e.target.value); }} /> : null}
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
          <Button variant="outlined" startIcon={<Icon name="check" fontSize="small" />} loading={test.pending} onClick={() => { test.send({ kind, path }, { then: (r) => { if (r.ok) setTested(r); } }); }}>Test access</Button>
          {tested ? <Box sx={{ display: "flex", gap: 0.5, alignItems: "center", fontSize: 13, color: "success.main" }}><Icon name="check" fontSize="small" />{tested.message}</Box> : null}
          <Box sx={{ flex: 1 }} />
          <Button variant="contained" disabled={!tested} title={tested ? "" : "Test access first"} onClick={add}>Add this source</Button>
        </Box>
      </>
    );
  }
  return (
    <Box sx={{ p: 2, border: "1.5px solid", borderColor: "primary.main", borderRadius: 3, display: "flex", flexDirection: "column", gap: 1.5 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.25 }}><SourceIcon kind={kind} /><b>{t?.label}</b></Box>
      {body}
    </Box>
  );
}

function Wizard({ w }: { w: CollectionWizard }) {
  const [d, set] = useState<Draft>(() => start(w));
  const [step, setStep] = useState(0);
  const [pick, setPick] = useState<SourceKind | null>(null);
  const notify = useNotify();
  const navigate = useNavigate();
  const create = useApiSend(api.createCollection);
  const label = (k: SourceKind) => w.sourceTypes.find((t) => t.kind === k)?.label ?? k;
  const files = d.sources.reduce((s, x) => s + x.files, 0) + d.uploads.length;
  const pages = Math.round(files * 17.6);
  const next = () => {
    if (step === 0 && !d.name.trim()) { notify("Give the collection a name", "info"); return; }
    if (step === 1 && !d.sources.length && !d.uploads.length) { notify("Add at least one source or upload files", "info"); return; }
    setStep(step + 1);
  };
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  return (
    <>
      <Box component="ol" sx={{ display: "flex", gap: 0.75, flexWrap: "wrap", listStyle: "none", m: 0, p: 0 }}>
        {STEPS.map((s, i) => (
          <li key={s}>
            <Chip
              clickable={i <= step + 1}
              disabled={i > step + 1}
              color={i === step ? "primary" : "default"}
              variant={i === step ? "filled" : "outlined"}
              aria-current={i === step ? "step" : undefined}
              icon={i < step ? <Icon name="check" sx={{ fontSize: 14 }} /> : undefined}
              label={i < step ? s : `${String(i + 1)} ${s}`}
              onClick={() => { if (i <= step + 1) setStep(i); }}
            />
          </li>
        ))}
      </Box>
      <Panel outlined>
        {step === 0 ? (
          <>
            <TextField label="Name" placeholder="e.g. Commercial circulars 2020–2026" value={d.name} onChange={(e) => { set({ ...d, name: e.target.value }); }} autoFocus />
            <TextField label="What is in it, and who is it for?" placeholder="Shown to assistant owners when they choose collections" multiline minRows={3} value={d.description} onChange={(e) => { set({ ...d, description: e.target.value }); }} />
            <Columns cols={2}>
              {sel("Department", d.department, w.departments, (v) => { set({ ...d, department: v }); })}
              <TextField select label="Knowledge owner" helperText="Keeps it current, approves documents added by others." value={d.ownerId} onChange={(e) => { set({ ...d, ownerId: e.target.value }); }}>
                {w.owners.map((o) => <MenuItem key={o.id} value={o.id}>{o.name} · {o.department}</MenuItem>)}
              </TextField>
            </Columns>
          </>
        ) : null}
        {step === 1 ? (
          <>
            <Text muted>Where do the documents come from? Add one or more sources. Synced sources stay up to date on their own; uploads are added by hand.</Text>
            <Columns cols={3}>
              {w.sourceTypes.map((t) => {
                const added = t.kind === "upload" ? d.uploads.length > 0 : d.sources.some((s) => s.kind === t.kind);
                return (
                  <ButtonBase key={t.kind} onClick={() => { setPick(t.kind); }} sx={{ display: "flex", flexDirection: "column", alignItems: "stretch", gap: 0.75, p: 1.75, textAlign: "left", border: pick === t.kind ? "2px solid" : "1px solid", borderColor: pick === t.kind ? "primary.main" : "divider", borderRadius: 3 }}>
                    <Box sx={{ display: "flex", alignItems: "center" }}><SourceIcon kind={t.kind} /><Box sx={{ flex: 1 }} />{added ? <StatusChip label="Added" tone="ok" /> : t.connector ? <StatusChip label={t.connector} tone={t.connector === "Not connected" ? "warn" : "mut"} /> : null}</Box>
                    <b style={{ fontSize: 13 }}>{t.label}</b>
                    <Box sx={{ fontSize: 12, color: "text.secondary" }}>{t.description}</Box>
                  </ButtonBase>
                );
              })}
            </Columns>
            {pick ? <SourceForm key={pick} kind={pick} w={w} d={d} set={set} onDone={() => { if (pick !== "upload") notify(`${label(pick)} added`); setPick(null); }} /> : null}
            {d.sources.length || d.uploads.length ? (
              <Panel title="Sources in this collection" outlined>
                {d.sources.map((s, i) => (
                  <Box key={`${s.kind}${s.path}`} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                    <SourceIcon kind={s.kind} size={26} /><Box sx={{ flex: 1 }}><b>{label(s.kind)}</b> · {s.path}</Box><Text muted>{s.files.toLocaleString("en-IN")} files</Text>
                    <IconButton size="small" aria-label="Remove source" onClick={() => { set({ ...d, sources: d.sources.filter((_, j) => j !== i) }); }}><Icon name="x" fontSize="small" /></IconButton>
                  </Box>
                ))}
                {d.uploads.length ? (
                  <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                    <SourceIcon kind="upload" size={26} /><Box sx={{ flex: 1 }}><b>Upload files</b> · Uploaded files</Box><Text muted>{d.uploads.length} files</Text>
                    <IconButton size="small" aria-label="Remove uploads" onClick={() => { set({ ...d, uploads: [] }); }}><Icon name="x" fontSize="small" /></IconButton>
                  </Box>
                ) : null}
              </Panel>
            ) : null}
          </>
        ) : null}
        {step === 2 ? (
          <>
            <Text>File types</Text>
            <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
              {w.fileTypes.map((t) => <FormControlLabel key={t} sx={{ border: "1px solid", borderColor: "divider", borderRadius: 2, pr: 1.5, m: 0 }} control={<Checkbox size="small" checked={d.fileTypes.includes(t)} onChange={() => { set({ ...d, fileTypes: toggle(d.fileTypes, t) }); }} />} label={t} />)}
            </Box>
            <TextField label="Leave out files matching" helperText="Comma-separated. Drafts, archives and temporary files are left out by default." value={d.exclude} onChange={(e) => { set({ ...d, exclude: e.target.value }); }} />
            <Columns cols={3}>
              <TextField type="date" label="Only files changed after" value={d.after} onChange={(e) => { set({ ...d, after: e.target.value }); }} slotProps={{ inputLabel: { shrink: true } }} />
              {sel("Largest file", "200 MB", ["200 MB", "50 MB", "1 GB"], () => undefined)}
              {sel("Duplicates", "Keep one copy", ["Keep one copy", "Keep all"], () => undefined)}
            </Columns>
            <Callout>Scanned pages and photos are read by Lens with Bengali, Hindi, Odia and English text recognition. Password-protected files are listed for the owner to fix.</Callout>
          </>
        ) : null}
        {step === 3 ? (
          <>
            <Text>Who can find these documents in answers?</Text>
            {ACCESS.map(([k, l, note]) => (
              <FormControlLabel key={k} sx={{ alignItems: "flex-start", m: 0, p: 1.25, border: "1px solid", borderColor: "divider", borderRadius: 2 }} control={<Radio size="small" checked={d.access === k} onChange={() => { set({ ...d, access: k }); }} />} label={<Box><b style={{ fontSize: 13 }}>{l}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{note}</Box></Box>} />
            ))}
            <Text>{d.access === "Mirror source" ? "Also limit to these groups (optional)" : "Groups"}</Text>
            <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
              {w.groups.map((g) => <Chip key={g.name} clickable color={d.groups.includes(g.name) ? "primary" : "default"} variant={d.groups.includes(g.name) ? "filled" : "outlined"} label={`${g.name} · ${String(g.members)}`} onClick={() => { set({ ...d, groups: toggle(d.groups, g.name) }); }} />)}
            </Box>
            <Columns cols={2}>
              {sel("Sensitivity", d.sensitivity, w.sensitivities, (v) => { set({ ...d, sensitivity: v }); })}
              {sel("Personal data in documents", d.pii, w.piiRules, (v) => { set({ ...d, pii: v }); })}
            </Columns>
            <SettingRow label="Assistant owners can add documents from the workspace" note="They go to the knowledge owner for review before anyone can find them">
              <Switch size="small" checked={d.ownerUploads} onChange={(_, on) => { set({ ...d, ownerUploads: on }); }} slotProps={{ input: { "aria-label": "Assistant owners can add documents" } }} />
            </SettingRow>
          </>
        ) : null}
        {step === 4 ? (
          <>
            <Columns cols={2}>
              {sel("Reading profile", d.profile, w.profiles, (v) => { set({ ...d, profile: v }); })}
              {sel("Effective date comes from", d.effectiveFrom, w.effectiveFrom, (v) => { set({ ...d, effectiveFrom: v }); })}
            </Columns>
            {sel("When a newer version arrives", "Newest by effective date wins; older kept as superseded", ["Newest by effective date wins; older kept as superseded", "Replace the old version", "Keep both, ask the owner"], () => undefined)}
            <Columns cols={2}>
              <TextField select label="Refresh" helperText="Live works for SharePoint and Google Drive; file shares and e-Office use the schedule." value={d.schedule} onChange={(e) => { set({ ...d, schedule: e.target.value }); }}>{w.schedules.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
              {sel("Files deleted at the source", "Remove from answers at the next sync", ["Remove from answers at the next sync", "Keep, marked as withdrawn"], () => undefined)}
            </Columns>
          </>
        ) : null}
        {step === 5 ? (
          <>
            <Panel title={d.name || "New collection"} outlined>
              <KeyValues items={[
                { label: "Department", value: d.department },
                { label: "Owner", value: w.owners.find((o) => o.id === d.ownerId)?.name ?? "" },
                { label: "Sources", value: [...d.sources.map((s) => `${label(s.kind)} · ${s.path}`), ...(d.uploads.length ? [`Upload files · ${String(d.uploads.length)} files`] : [])].join("; ") || "None – go back and add one" },
                { label: "Includes", value: `${d.fileTypes.join(", ")} · leaves out ${d.exclude}` },
                { label: "Access", value: `${d.access === "Mirror source" ? "Mirrors source permissions" : d.access === "Groups" ? `Groups: ${d.groups.join(", ")}` : "Named people"} · ${d.sensitivity}` },
                { label: "Personal data", value: d.pii },
                { label: "Reading", value: d.profile },
                { label: "Refresh", value: d.schedule },
              ]} />
            </Panel>
            <StatGrid stats={[
              { label: "Files found", value: files.toLocaleString("en-IN"), tone: "pri", icon: "file" },
              { label: "Pages to read", value: `~${pages.toLocaleString("en-IN")}`, tone: "sec", icon: "book" },
              { label: "First read on GPU pool B", value: `~${String(Math.max(1, Math.round((pages / 9000) * 10) / 10))} h`, tone: "warn", icon: "clock" },
              { label: "Storage in Vault", value: `${String(Math.max(1, Math.round(((pages * 0.11) / 1024) * 10) / 10))} GB`, tone: "ok", icon: "server" },
            ]} />
            <Callout>Files are copied into your Utinix store in your data centre. Utinix only reads from the sources; nothing is written back.</Callout>
          </>
        ) : null}
      </Panel>
      <Box sx={{ display: "flex", alignItems: "center" }}>
        {step ? <Button startIcon={<Icon name="left" fontSize="small" />} onClick={() => { setStep(step - 1); }}>Back</Button> : null}
        <Box sx={{ flex: 1 }} />
        {step < 5 ? <Button variant="contained" onClick={next}>Next: {STEPS[step + 1]}</Button> : (
          <Button
            variant="contained"
            startIcon={<Icon name="play" fontSize="small" />}
            disabled={!d.sources.length && !d.uploads.length}
            loading={create.pending}
            onClick={() => {
              create.send(d, { done: () => "Collection created · first read started", then: (c) => { void navigate(`/collection/${c.id}`); } });
            }}
          >
            Create and start first read
          </Button>
        )}
      </Box>
    </>
  );
}

export default function KnowledgeNewPage() {
  const q = useApiQuery(api.getCollectionWizard);
  const navigate = useNavigate();
  return (
    <Section>
      <PageHeader title="New collection" subtitle="Create a collection, connect where its documents live, and choose who can find them." actions={<Button onClick={() => { void navigate("/knowledge/collections"); }}>Cancel</Button>} />
      <Loadable query={q}>{(w) => <Wizard w={w} />}</Loadable>
    </Section>
  );
}
