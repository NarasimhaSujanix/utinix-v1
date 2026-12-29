// Knowledge › one collection (/collection/:id/:tab). Tabs: Overview, Documents, Sources,
// Reading quality, Sync history, Access, Settings. While the first read runs, the overview shows
// its progress and the page refreshes itself.
// Data: knowledge.getCollection and the collection actions (sync, upload, document and source
// actions, quality actions, update, delete).
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import * as accessApi from "../../api/endpoints/access";
import * as aapi from "../../api/endpoints/assistants";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { CollectionDetail, CollectionDoc, CollectionSource, SourceKind } from "../../api/types/knowledge";
import {
  Breakdown, Callout, Columns, ConfirmDialog, Crumbs, Heading, Icon, KeyValues, Loadable, Modal, NavButton, NavLink, PageHeader, PageTabs, Panel,
  RowTable, SegmentFilter, Section, SettingRow, SettingSelect, SettingSwitch, SidePanel, Split, StatGrid, StatusChip, Text,
} from "../../components";
import { CollectionAccessEditor } from "../access/CollectionAccessEditor";
import { ConnectDrive, FileTag, SourceIcon, UploadFiles, docStatus } from "./collectionParts";

const TYPES: [SourceKind, string, string][] = [
  ["upload", "Upload files", "Drag in files or a folder. Stored in your Utinix store."],
  ["sharepoint", "SharePoint / OneDrive", "A site, library or folders. Permissions kept."],
  ["gdrive", "Google Drive", "A shared drive or folders. Sharing kept."],
  ["share", "Windows file share", "A path on a file server, read with a service account."],
  ["eoffice", "NIC e-Office", "File categories from e-Office, as each user."],
  ["web", "Web pages", "Approved sites, re-checked on a schedule."],
];
const SCHEDULES = ["Live (change notifications)", "Hourly", "Daily 02:00", "Weekly, Monday", "Manual only"];

function SourceCard({ c, s, full }: { c: CollectionDetail; s: CollectionSource; full?: boolean }) {
  const params = { collectionId: c.id, sourceIndex: String(s.index) };
  const sync = useApiSend(api.syncCollectionSource);
  const upd = useApiSend(api.updateCollectionSource);
  const rm = useApiSend(api.removeCollectionSource);
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [path, setPath] = useState(s.path);
  const [schedule, setSchedule] = useState(s.schedule);
  return (
    <Panel outlined>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
        <SourceIcon kind={s.kind} />
        <Box sx={{ flex: 1, minWidth: 200 }}><b style={{ fontSize: 13 }}>{s.label}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{s.path}</Box></Box>
        <StatusChip label={s.status} tone={s.status === "Healthy" ? "ok" : "warn"} />
        {s.kind === "upload" ? null : <><IconButton size="small" aria-label="More for this source" aria-haspopup="menu" onClick={(e) => { setMenu(e.currentTarget); }}><Icon name="more" fontSize="small" /></IconButton>
        <Menu anchorEl={menu} open={menu !== null} onClose={() => { setMenu(null); }}>
          <MenuItem onClick={() => { setMenu(null); setEditing(true); }}><Icon name="pencil" fontSize="small" sx={{ mr: 1 }} />Edit what’s included</MenuItem>
          <MenuItem disabled={sync.pending} onClick={() => { setMenu(null); sync.send({}, { params, done: (r) => r.message }); }}><Icon name="retry" fontSize="small" sx={{ mr: 1 }} />Sync now</MenuItem>
          <MenuItem onClick={() => { setMenu(null); upd.send({ paused: s.status !== "Paused" }, { params, done: (r) => r.message }); }}><Icon name={s.status === "Paused" ? "play" : "pause"} fontSize="small" sx={{ mr: 1 }} />{s.status === "Paused" ? "Resume" : "Pause"} syncing</MenuItem>
          <MenuItem onClick={() => { setMenu(null); setRemoving(true); }} sx={{ color: "error.main" }}><Icon name="trash" fontSize="small" sx={{ mr: 1 }} />Remove source</MenuItem>
        </Menu></>}
      </Box>
      <Box sx={{ display: "flex", gap: 2, flexWrap: "wrap", fontSize: 12, color: "text.secondary" }}>
        <span>{s.files.toLocaleString("en-IN")} files</span><span>Refresh: {s.schedule}</span><span>Last: {s.last}</span><span>Permissions: {s.permissions}</span>
      </Box>
      {full ? (
        <KeyValues items={[
          { label: "Reads with", value: s.kind === "upload" ? s.signsInAs : <>{s.signsInAs} <NavLink to="/knowledge/sources">Sign-in settings</NavLink></> },
          { label: "At the source", value: s.kind === "upload" ? "—" : "Read only · nothing is written back" },
          ...(s.credentials ? [{ label: "Credentials", value: s.credentials }] : []),
        ]} />
      ) : null}
      {s.kind !== "upload" ? <Box><Button size="small" variant="outlined" startIcon={<Icon name="folder" sx={{ fontSize: 14 }} />} onClick={() => { setEditing(true); }}>Change what’s included</Button></Box> : null}
      {editing ? (
        <Modal open onClose={() => { setEditing(false); }} title={`What ${s.label} includes`} footer={<><Button onClick={() => { setEditing(false); }}>Cancel</Button><Button variant="contained" loading={upd.pending} onClick={() => { upd.send({ path, schedule }, { params, done: (r) => r.message, then: () => { setEditing(false); } }); }}>Save</Button></>}>
          <TextField label="Location" value={path} onChange={(e) => { setPath(e.target.value); }} />
          <TextField label="Leave out files matching" defaultValue="*draft*, */Archive/*, ~$*" />
          <TextField select label="Refresh" value={schedule} onChange={(e) => { setSchedule(e.target.value); }}>{[...new Set([s.schedule, ...SCHEDULES])].map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
        </Modal>
      ) : null}
      <ConfirmDialog open={removing} title="Remove this source?" text="Its documents are removed from the collection at the next sync. Nothing is deleted at the source." confirm="Remove" pending={rm.pending} onClose={() => { setRemoving(false); }} onConfirm={() => { rm.send(undefined, { params, done: (r) => r.message, then: () => { setRemoving(false); } }); }} />
    </Panel>
  );
}

function AddSource({ c, onClose }: { c: CollectionDetail; onClose: () => void }) {
  const send = useApiSend(api.addCollectionSource);
  const wiz = useApiQuery(api.getCollectionWizard);
  const driveOff = wiz.data?.sourceTypes.find((t) => t.kind === "gdrive")?.connector === "Not connected";
  const [then, setThen] = useState<"upload" | "drive" | null>(null);
  if (then === "upload") return <UploadFiles collectionId={c.id} onClose={onClose} />;
  if (then === "drive") return <ConnectDrive onClose={onClose} />;
  return (
    <Modal open onClose={onClose} title="Add a source">
      <Columns cols={2}>
        {TYPES.map(([k, l, d]) => (
          <ButtonBase key={k} onClick={() => { if (k === "upload") setThen("upload"); else if (k === "gdrive" && driveOff) setThen("drive"); else send.send({ kind: k }, { params: { collectionId: c.id }, done: (r) => r.message, then: onClose }); }} sx={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 0.5, p: 1.5, textAlign: "left", border: "1px solid", borderColor: "divider", borderRadius: 3 }}>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><SourceIcon kind={k} size={26} /><b style={{ fontSize: 13 }}>{l}</b></Box>
            <Box sx={{ fontSize: 12, color: "text.secondary" }}>{d}</Box>
            {k === "gdrive" && driveOff ? <StatusChip label="Connect first" tone="warn" /> : null}
          </ButtonBase>
        ))}
      </Columns>
    </Modal>
  );
}

function FirstReadCard({ c }: { c: CollectionDetail }) {
  const g = c.firstRead;
  if (!g) return null;
  return (
    <Panel outlined>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><CircularProgress size={16} /><b style={{ flex: 1 }}>First read in progress</b><Text muted>{g.pct}% · GPU pool B</Text></Box>
      <Columns cols={5}>
        {g.stages.map((s) => (
          <Box key={s.label} sx={{ p: 1.5, borderRadius: 2, bgcolor: "action.hover" }}>
            <Box sx={{ fontSize: 12, color: "text.secondary" }}>{s.label}</Box>
            <Box sx={{ fontSize: 20, fontWeight: 700 }}>{s.count.toLocaleString("en-IN")}</Box>
            <LinearProgress variant="determinate" value={(s.count / Math.max(1, g.total)) * 100} sx={{ height: 5, borderRadius: 3 }} aria-label={s.label} />
          </Box>
        ))}
      </Columns>
      <Box sx={{ display: "flex", gap: 2, flexWrap: "wrap", fontSize: 13 }}>
        <span>Read cleanly so far: <b>{g.clean}</b></span><span>Tables recovered: <b>{g.tables.toLocaleString("en-IN")}</b></span><span>Scripts: <b>English, Bengali</b></span>
        <Box component="span" sx={{ color: "error.main" }}>{g.lowPages} pages need a better scan</Box>
      </Box>
      <Text muted>{g.held} held for personal data · {g.failed} could not be read · checks: malware scan, personal data, duplicates, versions</Text>
    </Panel>
  );
}

function DocActions({ c, d }: { c: CollectionDetail; d: CollectionDoc }) {
  const send = useApiSend(api.documentAction);
  const act = (action: "approve" | "reject" | "mask") => { send.send({ action }, { params: { collectionId: c.id, docIndex: String(d.index) }, done: (r) => r.message }); };
  return (
    <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 0.5 }}>
      {d.status === "Held" ? <Button size="small" variant="outlined" onClick={() => { act("mask"); }}>Mask and index</Button> : null}
      <Button size="small" onClick={() => { act("reject"); }}>Reject</Button>
      {d.status !== "Held" ? <Button size="small" variant="contained" onClick={() => { act("approve"); }}>Approve</Button> : null}
    </Box>
  );
}

function Overview({ c, onUpload }: { c: CollectionDetail; onUpload: () => void }) {
  const waiting = c.documents.filter((d) => d.status === "Needs review" || d.status === "Held");
  return (
    <>
      {c.firstRead ? <FirstReadCard c={c} /> : <StatGrid stats={c.stats} />}
      <Split>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <Heading>How documents get in</Heading>
          {c.sources.map((s) => <SourceCard key={`${String(s.index)}-${s.path}`} c={c} s={s} />)}
          <Panel outlined>
            <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
              <Icon name="users" />
              <Box sx={{ flex: 1, minWidth: 220 }}><b style={{ fontSize: 13 }}>Added by people</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>The owner and editors upload here; assistant owners add from the workspace. Additions by others wait for review.</Box></Box>
              <Button size="small" variant="outlined" startIcon={<Icon name="upload" sx={{ fontSize: 14 }} />} onClick={onUpload}>Upload files</Button>
            </Box>
          </Panel>
          {waiting.length ? (
            <>
              <Heading>Waiting for review</Heading>
              <RowTable
                rows={waiting.map((d) => ({ ...d, id: String(d.index) }))}
                columns={[
                  { label: "Document", width: "40%", render: (d) => <Box sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}><FileTag t={d.type} /><b>{d.name}</b></Box> },
                  { label: "Why", width: "34%", render: (d) => <Text>{d.status === "Held" ? `Personal data: ${d.note}` : `Added by ${d.addedBy || "an assistant owner"} from the workspace`}</Text> },
                  { label: "", width: "26%", align: "right", render: (d) => <DocActions c={c} d={d} /> },
                ]}
              />
            </>
          ) : null}
        </Box>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {c.firstRead ? null : (
            <Panel title="Reading quality" aside={<NavLink to={`/collection/${c.id}/quality`}>Details</NavLink>}>
              <Breakdown items={c.quality.bars} />
              {c.quality.low.length ? <Box sx={{ fontSize: 12, color: "error.main" }}>{c.quality.low.length} documents have pages that need attention</Box> : null}
            </Panel>
          )}
          <Panel title="About">
            <KeyValues items={[{ label: "Owner", value: c.owner }, { label: "Department", value: c.department }, { label: "Sensitivity", value: c.sensitivity }, { label: "Access", value: c.access === "Mirror source" ? "Mirrors source permissions" : c.access }, { label: "Reading", value: c.profile }, { label: "Refresh", value: c.refresh }]} />
          </Panel>
          <UsedBy c={c} />
          <Panel title="Try it">
            <Text muted>See what a person would get from this collection.</Text>
            <Box><NavButton to="/access/tester" label="Test as a user" icon="search" /></Box>
          </Panel>
        </Box>
      </Split>
    </>
  );
}

function DocPanel({ c, d, onClose }: { c: CollectionDetail; d: CollectionDoc; onClose: () => void }) {
  const send = useApiSend(api.documentAction);
  const act = (action: "reject" | "supersede" | "reread") => { send.send({ action }, { params: { collectionId: c.id, docIndex: String(d.index) }, done: (r) => r.message, then: () => { if (action !== "reread") onClose(); } }); };
  const passages = /Leave/.test(d.name)
    ? [["Clause 11.2 · Earned leave", "Regular employees earn 30 days of earned leave a year…"], ["Clause 11.3 · Encashment", "Earned leave may be encashed at retirement up to 300 days…"], ["Table 4 · Leave by category", "Category · days · carry forward · approving authority"]]
    : [["Para 1 · Subject and reference", `Sub: ${d.name.replace(/\.\w+$/, "")} – reference to earlier orders…`], ["Para 2 · What changes and from when", `With effect from ${d.effective}, the following shall apply…`], ["Annexure · Table", "Columns and rows kept, one passage per row group"]];
  return (
    <SidePanel
      open
      onClose={onClose}
      title={d.name}
      sub={`${c.sources[0]?.label ?? ""}${d.path}`}
      footer={<>
        <Button startIcon={<Icon name="retry" fontSize="small" />} onClick={() => { act("reread"); }}>Re-read</Button>
        <Button onClick={() => { act("supersede"); }}>Mark superseded</Button>
        <Box sx={{ flex: 1 }} />
        <Button color="error" variant="outlined" onClick={() => { act("reject"); }}>Remove from collection</Button>
      </>}
    >
      <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>{docStatus(d.status)}<Text muted>{d.version} · effective {d.effective} · {d.pages} pages</Text></Box>
      {d.note ? <Callout>{d.note}</Callout> : null}
      <Text>Reading quality</Text>
      {d.quality ? <><Breakdown items={[{ label: "Pages read cleanly", value: `${String(d.quality)}%`, pct: d.quality }, { label: "Tables recovered", value: d.tables ? `${String(Math.min(100, d.quality + 1))}%` : "0%", pct: d.tables ? Math.min(100, d.quality + 1) : 0 }]} /><Text muted>{d.tables} tables · {d.quality < 95 ? "some pages are hard to read – see Reading quality" : "no pages need attention"}</Text></> : <Box sx={{ fontSize: 13, color: "error.main" }}>Could not be read</Box>}
      <Text>Who can find it</Text>
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, alignItems: "center" }}>{c.groups.map((g) => <StatusChip key={g} label={g} tone="mut" />)}{c.access === "Mirror source" ? <Text muted>mirrored from the source</Text> : null}</Box>
      <Text>Passages (how Lens split it)</Text>
      {passages.map(([h = "", t = ""], k) => (
        <Box key={h} sx={{ p: 1.25, borderRadius: 2, bgcolor: "action.hover", fontSize: 12 }}><Box sx={{ display: "flex" }}><b style={{ flex: 1 }}>{h}</b><Box component="span" sx={{ color: "text.secondary" }}>p. {1 + k * 2}</Box></Box><Box sx={{ color: "text.secondary" }}>{t}</Box></Box>
      ))}
      <Text>Versions</Text>
      <Box sx={{ display: "flex", gap: 1, fontSize: 13 }}><Icon name="clock" fontSize="small" />{d.version} · {d.effective}{d.status === "Superseded" ? " · replaced by a newer version" : " · current"}</Box>
    </SidePanel>
  );
}

const DOC_FILTERS = ["All", "Indexed", "Needs review", "Held", "Failed", "Superseded"];

function Documents({ c, onUpload }: { c: CollectionDetail; onUpload: () => void }) {
  const [f, setF] = useState("All");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const rows = c.documents.filter((d) => (f === "All" || d.status === f) && (!q || d.name.toLowerCase().includes(q.toLowerCase())));
  const doc = c.documents.find((d) => d.index === open);
  return (
    <>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
        <TextField size="small" placeholder="Search documents" value={q} onChange={(e) => { setQ(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Search documents" } }} />
        <SegmentFilter label="Status" options={DOC_FILTERS} value={f} onChange={setF} />
        <Box sx={{ flex: 1 }} />
        <Button variant="contained" startIcon={<Icon name="upload" fontSize="small" />} onClick={onUpload}>Upload files</Button>
      </Box>
      <RowTable
        rows={rows.map((d) => ({ ...d, id: String(d.index) }))}
        empty={c.firstRead ? "Documents appear here as they are indexed." : "No documents match."}
        onRowClick={(d) => { setOpen(d.index); }}
        rowLabel={(d) => `Details for ${d.name}`}
        columns={[
          { label: "Document", width: "27%", render: (d) => <Box><Box sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}><FileTag t={d.type} /><b>{d.name}</b></Box>{d.note ? <Box sx={{ fontSize: 12, color: "text.secondary" }}>{d.note}</Box> : null}</Box> },
          { label: "Where it came from", width: "21%", render: (d) => <Box sx={{ fontSize: 12, color: "text.secondary" }}>{c.sources[0]?.label} › {d.path.replace(/^\//, "").replace(/\//g, " › ")}</Box> },
          { label: "Version", width: "8%", render: (d) => <Text>{d.version}</Text> },
          { label: "Effective", width: "10%", render: (d) => <Text>{d.effective}</Text> },
          { label: "Pages", width: "6%", align: "right", render: (d) => d.pages },
          { label: "Read quality", width: "11%", render: (d) => (d.quality ? <Box sx={{ display: "flex", alignItems: "center", gap: 0.75 }}><LinearProgress variant="determinate" value={d.quality} color={d.quality < 95 ? "warning" : "primary"} sx={{ flex: 1, maxWidth: 70, height: 5, borderRadius: 3 }} aria-label="Read quality" /><Box component="span" sx={{ fontSize: 12 }}>{d.quality}%</Box></Box> : <Text muted>—</Text>) },
          { label: "Status", width: "11%", render: (d) => docStatus(d.status) },
          { label: "", width: "6%", align: "right", render: () => <Icon name="right" fontSize="small" /> },
        ]}
      />
      {doc ? <DocPanel c={c} d={doc} onClose={() => { setOpen(null); }} /> : null}
    </>
  );
}

function Quality({ c }: { c: CollectionDetail }) {
  const send = useApiSend(api.qualityAction);
  const q = c.quality;
  return (
    <>
      <Text muted>How well Lens read this collection’s documents. Lens reads every file as it comes in: text, scans and handwriting, headings, clauses and tables. Pages it could not read well are listed here so the owner can fix them.</Text>
      <StatGrid stats={q.stats} />
      <Split>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <Heading>Pages that need attention</Heading>
          <RowTable
            rows={q.low.map((x) => ({ ...x, id: String(x.index) }))}
            empty="Every page was read cleanly."
            columns={[
              { label: "Document", width: "32%", render: (x) => <b style={{ fontSize: 13 }}>{x.document}</b> },
              { label: "Pages", width: "14%", render: (x) => <Text>{x.pages}</Text> },
              { label: "Problem", width: "24%", render: (x) => <Text>{x.problem}</Text> },
              {
                label: "", width: "30%", align: "right",
                render: (x) => (
                  <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 0.5, flexWrap: "wrap" }}>
                    <Button size="small" onClick={() => { send.send({ action: "accept" }, { params: { collectionId: c.id, itemIndex: String(x.index) }, done: (r) => r.message }); }}>Accept as is</Button>
                    <Button size="small" variant={x.fix !== "Accept as is" ? "contained" : "outlined"} onClick={() => { send.send({ action: "fix" }, { params: { collectionId: c.id, itemIndex: String(x.index) }, done: (r) => r.message }); }}>{x.fix === "Re-scan" ? "Ask for a re-scan" : x.fix === "Re-read as table" ? "Re-read as table" : "Re-read"}</Button>
                  </Box>
                ),
              },
            ]}
          />
          <Heading>By kind of document</Heading>
          <RowTable
            rows={q.kinds.map((k) => ({ ...k, id: k.kind }))}
            columns={[
              { label: "Kind", width: "34%", render: (k) => k.kind },
              { label: "Documents", width: "16%", align: "right", render: (k) => k.documents.toLocaleString("en-IN") },
              { label: "Read cleanly", width: "25%", render: (k) => <Breakdown items={[{ label: "", value: `${String(k.clean)}%`, pct: k.clean }]} /> },
              { label: "Tables recovered", width: "25%", render: (k) => (k.tables ? <Breakdown items={[{ label: "", value: `${String(k.tables)}%`, pct: k.tables }]} /> : <Text muted>—</Text>) },
            ]}
          />
        </Box>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <Panel title="Scripts found"><Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>{q.scripts.map((s) => <StatusChip key={s} label={s} tone="sec" />)}</Box></Panel>
          <Panel title="Labels on every passage"><Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>{["department", "document type", "date", "version", "access"].map((s) => <StatusChip key={s} label={s} tone="mut" />)}</Box></Panel>
          <Panel title="Reading profile"><Text>{c.profile}</Text><NavLink to={`/collection/${c.id}/settings`}>Change</NavLink></Panel>
        </Box>
      </Split>
    </>
  );
}

/** Assistants that search this collection: the same list as each assistant's Knowledge tab, from this side. */
function UsedBy({ c }: { c: CollectionDetail }) {
  const set = useApiSend(aapi.setAssistantCollection);
  const all = useApiQuery(aapi.listAssistants);
  const [adding, setAdding] = useState(false);
  const [pick, setPick] = useState("");
  const free = (all.data?.items ?? []).filter((a) => !c.usedBy.some((u) => u.id === a.id));
  const use = (assistantId: string, used: boolean, then?: () => void) => { set.send({ used }, { params: { assistantId, index: c.id }, done: () => `${c.name} ${used ? "added to" : "removed from"} ${all.data?.items.find((a) => a.id === assistantId)?.name ?? "the assistant"} · recorded in audit log`, ...(then ? { then } : {}) }); };
  return (
    <Panel title="Used by">
      {c.usedBy.length ? c.usedBy.map((u) => (
        <Box key={u.id} sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}>
          <Icon name="sparkle" fontSize="small" /><Box sx={{ flex: 1 }}><NavLink to={`/assistant/${u.id}/knowledge`}>{u.name}</NavLink></Box>
          <IconButton size="small" aria-label={`Stop ${u.name} searching ${c.name}`} onClick={() => { use(u.id, false); }}><Icon name="x" fontSize="small" /></IconButton>
        </Box>
      )) : <Text muted>Not used by an assistant yet.</Text>}
      <Box><Button size="small" startIcon={<Icon name="plus" fontSize="small" />} disabled={!free.length} onClick={() => { setPick(free[0]?.id ?? ""); setAdding(true); }}>Add to an assistant</Button></Box>
      <Modal open={adding} onClose={() => { setAdding(false); }} title={`Use ${c.name} in an assistant`} footer={<><Button onClick={() => { setAdding(false); }}>Cancel</Button><Button variant="contained" loading={set.pending} disabled={!pick} onClick={() => { use(pick, true, () => { setAdding(false); }); }}>Add</Button></>}>
        <TextField select label="Assistant" value={pick} onChange={(e) => { setPick(e.target.value); }}>
          {free.map((a) => <MenuItem key={a.id} value={a.id}>{a.name} · {a.status}</MenuItem>)}
        </TextField>
        <Text muted>People still only find passages they are allowed to see.</Text>
      </Modal>
    </Panel>
  );
}

/** The same "who can find it" setting as Users & access › Document permissions: changing it here changes it there. */
function Access({ c }: { c: CollectionDetail }) {
  const p = { ep: api.updateCollection, params: { collectionId: c.id } };
  const perms = useApiQuery(accessApi.getDocumentPermissions);
  return (
    <>
      <Text muted>The same setting as Users &amp; access › <NavLink to="/access/documents">Document permissions</NavLink>. Changing it here changes it there.</Text>
      <Panel title="Who can find these documents" outlined>
        <Loadable query={perms}>
          {(v) => {
            const a = v.collections.find((x) => x.name === c.name);
            return a ? <CollectionAccessEditor key={`${a.id}-${a.template}-${String(a.groups.length)}`} c={a} view={v} /> : <Text muted>No access setting yet.</Text>;
          }}
        </Loadable>
      </Panel>
      <Panel title="Personal data and sensitivity" outlined>
        <SettingRow label="Sensitivity" note="Shown on every passage from this collection"><StatusChip label={c.sensitivity} tone={c.sensitivity === "Internal" ? "mut" : "err"} /></SettingRow>
        <SettingRow label="Personal data" note="Detected in documents during the check step"><SettingSelect {...p} field="pii" label="Personal data rule" value={c.pii} options={["Mask in answers", "Hold the document for owner review"]} /></SettingRow>
        <SettingRow label="Assistant owners can add documents" note="Their additions wait for the knowledge owner"><SettingSwitch {...p} field="ownerUploads" label="Assistant owners can add documents" value={c.ownerUploads} /></SettingRow>
      </Panel>
    </>
  );
}

function Settings({ c }: { c: CollectionDetail }) {
  const p = { ep: api.updateCollection, params: { collectionId: c.id } };
  const del = useApiSend(api.deleteCollection);
  const navigate = useNavigate();
  const [deleting, setDeleting] = useState(false);
  return (
    <>
      <Panel outlined>
        <SettingRow label="Reading profile" note="How Lens splits documents into passages"><SettingSelect {...p} field="profile" label="Reading profile" value={c.profile} options={["Policies and circulars", "Legal texts", "Technical manuals", "Scanned forms", "Spreadsheets and tables"]} /></SettingRow>
        <SettingRow label="Versions" note="When a newer version of a document arrives"><Text>{c.versions}</Text></SettingRow>
        <SettingRow label="Refresh" note="Applies to synced sources"><SettingSelect {...p} field="refresh" label="Refresh" value={c.refresh} options={SCHEDULES} /></SettingRow>
        <SettingRow label="Files deleted at the source"><Text>Removed from answers at the next sync</Text></SettingRow>
        <SettingRow label="Retention of copies" note="Copies in the Utinix store"><Text>Kept while the source has them, plus 30 days</Text></SettingRow>
      </Panel>
      <Panel title="Delete this collection" outlined>
        <Text muted>Removes all copies and passages from Utinix. Nothing is deleted at the sources. Assistants using it stop finding these documents.</Text>
        <Box><Button color="error" variant="outlined" onClick={() => { setDeleting(true); }}>Delete collection</Button></Box>
      </Panel>
      <ConfirmDialog open={deleting} title={`Delete ${c.name}?`} text="All copies and passages are removed from Utinix. Nothing is deleted at the sources." confirm="Delete" pending={del.pending} onClose={() => { setDeleting(false); }} onConfirm={() => { del.send(undefined, { params: { collectionId: c.id }, done: (r) => r.message, then: () => { void navigate("/knowledge/collections"); } }); }} />
    </>
  );
}

const TABS = ["overview", "documents", "sources", "quality", "syncs", "access", "settings"] as const;

export default function CollectionPage() {
  const { id = "" } = useParams();
  const { pathname } = useLocation();
  const tab = TABS.find((t) => pathname.endsWith(`/${t}`)) ?? "overview";
  const q = useApiQuery(api.getCollection, { collectionId: id }, undefined, { poll: [900, (c) => c.firstRead !== null] });
  const sync = useApiSend(api.syncCollection);
  const [dialog, setDialog] = useState<"upload" | "source" | null>(null);
  return (
    <Section>
      <Crumbs items={[{ label: "Knowledge", to: "/knowledge/collections" }, { label: "Collections", to: "/knowledge/collections" }]} />
      <Loadable query={q}>
        {(c) => {
          const waiting = c.quality.low.length;
          return (
            <>
              <PageHeader
                title={c.name}
                subtitle={`${c.department} · owner ${c.owner}${c.description ? ` · ${c.description}` : ""}`}
                actions={<>
                  <Button startIcon={<Icon name="retry" fontSize="small" />} disabled={c.firstRead !== null} loading={sync.pending} onClick={() => { sync.send({}, { params: { collectionId: c.id }, done: (r) => r.message }); }}>Sync now</Button>
                  <Button variant="contained" startIcon={<Icon name="upload" fontSize="small" />} onClick={() => { setDialog("upload"); }}>Add documents</Button>
                </>}
              />
              <PageTabs tabs={[
                { label: "Overview", to: `/collection/${c.id}/overview` },
                { label: "Documents", to: `/collection/${c.id}/documents`, badge: String(c.documents.length) },
                { label: "Sources", to: `/collection/${c.id}/sources`, badge: String(c.sources.length) },
                { label: "Reading quality", to: `/collection/${c.id}/quality`, ...(waiting ? { badge: String(waiting) } : {}) },
                { label: "Sync history", to: `/collection/${c.id}/syncs` },
                { label: "Access", to: `/collection/${c.id}/access` },
                { label: "Settings", to: `/collection/${c.id}/settings` },
              ]} />
              {tab === "overview" ? <Overview c={c} onUpload={() => { setDialog("upload"); }} /> : null}
              {tab === "documents" ? <Documents c={c} onUpload={() => { setDialog("upload"); }} /> : null}
              {tab === "sources" ? <>{c.sources.map((s) => <SourceCard key={`${String(s.index)}-${s.path}`} c={c} s={s} full />)}<Box><Button variant="outlined" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setDialog("source"); }}>Add a source</Button></Box></> : null}
              {tab === "quality" ? <Quality c={c} /> : null}
              {tab === "syncs" ? (
                <RowTable
                  rows={c.syncs.map((s, i) => ({ ...s, id: String(i) }))}
                  empty="No syncs yet."
                  columns={[
                    { label: "When", width: "16%", render: (s) => s.when },
                    { label: "Source", width: "22%", render: (s) => s.source },
                    { label: "Added", width: "12%", align: "right", render: (s) => s.added },
                    { label: "Changed", width: "12%", align: "right", render: (s) => s.changed },
                    { label: "Removed", width: "12%", align: "right", render: (s) => s.removed },
                    { label: "Failed", width: "12%", align: "right", render: (s) => (s.failed ? <Box component="span" sx={{ color: "error.main" }}>{s.failed}</Box> : 0) },
                    { label: "Took", width: "14%", render: (s) => s.took },
                  ]}
                />
              ) : null}
              {tab === "access" ? <Access c={c} /> : null}
              {tab === "settings" ? <Settings c={c} /> : null}
              {dialog === "upload" ? <UploadFiles collectionId={c.id} onClose={() => { setDialog(null); }} /> : null}
              {dialog === "source" ? <AddSource c={c} onClose={() => { setDialog(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
