// Knowledge › one collection (/collection/:id and its tabs: overview, documents, quality).
// Live: GET /admin/v1/collections/{collectionId} (AD-KN-03), and adding files from the browser,
// POST /admin/v1/uploads then POST /admin/v1/ingestions per file (AD-KN-17). While any document is
// still being read the page asks again every few seconds, and stops once none is. The overview
// shows the settings the wizard stored. A collection that sets the effective date per file asks
// for one date for each batch of files uploaded here. The Reading quality tab is this collection's
// part of Knowledge › Read quality (KN-06), from the same /admin/v1/read-quality routes. The
// server decides who may read those: the tab shows once it has answered, and a refusal hides it.
// Sources and syncs, assistants using it and settings are not built yet, so their tabs are hidden,
// not mocked (web/AGENTS.md).
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import TextField from "@mui/material/TextField";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link as RouterLink, useLocation, useParams } from "react-router";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import { PER_FILE_DATE, PROCESSING_POLL_MS, anyProcessing, collectionKeys, getCollection, type CollectionDetail, type CollectionDoc } from "../../api/live/collections";
import { listReadQuality, readQualityKeys } from "../../api/live/readQuality";
import { isLive } from "../../config/capabilities";
import type { Column } from "../../components";
import { Crumbs, KeyValues, Loadable, PageHeader, PageTabs, Panel, RowTable, Section, SegmentFilter, Split, StatGrid, StatusChip, Text } from "../../components";
import { reasonText } from "./IngestionLabels";
import { CollectionReadQuality } from "./KnowledgeQualityPage";
import { DOC_STATUSES, FilePickButton, UploadList, docStatus, docStatusTone, reviewPath, useCollectionUploads } from "./collectionParts";

type DocRow = CollectionDoc & { id: string };

/** What the note says, and where to deal with the document when the console has a page for it. */
function DocNote({ d }: { d: CollectionDoc }) {
  const to = reviewPath(d.status);
  return (
    <Box sx={{ fontSize: 12, color: "text.secondary" }}>
      {d.note ? <span>{reasonText(d.note)}</span> : null}
      {to ? <>{d.note ? " · " : null}<Link component={RouterLink} to={to} color="inherit" underline="always">Review in Quarantine</Link></> : null}
    </Box>
  );
}

const docColumns: Column<DocRow>[] = [
  { label: "Document", width: "40%", render: (d) => <Box sx={{ overflowWrap: "anywhere" }}><b style={{ fontSize: 13 }}>{d.name}</b></Box> },
  { label: "Type", width: "10%", render: (d) => <Text>{d.type || "—"}</Text> },
  { label: "Status", width: "16%", render: (d) => docStatus(d.status) },
  { label: "Note", width: "34%", render: (d) => <DocNote d={d} /> },
];

const DOC_FILTERS = ["All", ...DOC_STATUSES];

function Documents({ c }: { c: CollectionDetail }) {
  const [f, setF] = useState("All");
  const [q, setQ] = useState("");
  const rows = c.documents
    .filter((d) => (f === "All" || d.status === f) && (!q || d.name.toLowerCase().includes(q.toLowerCase())))
    .map((d): DocRow => ({ ...d, id: String(d.index) }));
  return (
    <>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
        <TextField size="small" placeholder="Search documents" value={q} onChange={(e) => { setQ(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Search documents" } }} />
        <SegmentFilter label="Status" options={DOC_FILTERS} value={f} onChange={setF} />
      </Box>
      <RowTable rows={rows} columns={docColumns} empty={c.documents.length ? "No documents match." : "No documents yet. Upload files to add them."} />
    </>
  );
}

/** How many documents are in each state, the ones that need a person first. */
function StatusCounts({ c }: { c: CollectionDetail }) {
  const counts = DOC_STATUSES.map((s) => [s, c.documents.filter((d) => d.status === s).length] as const).filter(([, n]) => n > 0);
  if (!counts.length) return <Text muted>No documents yet. Upload files to add them.</Text>;
  return (
    <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
      {counts.map(([s, n]) => <StatusChip key={s} label={`${s} · ${String(n)}`} tone={docStatusTone(s)} />)}
    </Box>
  );
}

/** The stored settings, in the words the wizard used. */
export function settingsItems(c: CollectionDetail): { label: string; value: string }[] {
  const inc = c.includes;
  return [
    { label: "Department", value: c.department || "None" },
    { label: "Knowledge owner", value: c.owner || "Unknown" },
    { label: "File types", value: inc.fileTypes.join(", ") || "None" },
    { label: "Leaves out", value: inc.exclude || "Nothing" },
    { label: "Largest file", value: `${String(inc.maxFileMb)} MB` },
    { label: "Duplicates", value: inc.duplicates },
    { label: "Personal data", value: c.pii },
    { label: "Reading profile", value: c.profile },
    { label: "Effective date", value: c.effectiveFrom },
    { label: "Newer versions", value: c.versions },
    { label: "Refresh", value: c.refresh },
  ].filter((kv) => kv.value);
}

function Overview({ c }: { c: CollectionDetail }) {
  return (
    <>
      {c.stats.length ? <StatGrid stats={c.stats} /> : null}
      <Split>
        <Panel title="Documents" outlined>
          <StatusCounts c={c} />
          {c.documents.some((d) => d.status === "Quarantined") ? <Link component={RouterLink} to="/knowledge/quarantine" color="inherit" underline="always" sx={{ fontSize: 13 }}>Review quarantined documents</Link> : null}
        </Panel>
        <Panel title="About" outlined>
          <KeyValues items={[
            { label: "Sensitivity", value: c.sensitivity },
            { label: "Who can find it", value: c.groups.length ? <Box sx={{ display: "flex", gap: 0.75, flexWrap: "wrap" }}>{c.groups.map((g) => <StatusChip key={g} label={g} tone="mut" />)}</Box> : "No groups" },
            ...(c.description ? [{ label: "Description", value: c.description }] : []),
          ]} />
        </Panel>
      </Split>
      <Panel title="How it is set up" outlined>
        <KeyValues items={settingsItems(c)} />
      </Panel>
    </>
  );
}

const TABS = ["overview", "documents", "quality"] as const;

/** The Reading quality tab, saying how many documents have pages nobody has looked at yet. */
const qualityTab = (base: string, toCheck: number) =>
  ({ label: "Reading quality", to: `${base}/quality`, ...(toCheck > 0 ? { badge: `${String(toCheck)} to check` } : {}) });

/** Files waiting for the one effective date a per-file collection needs before they upload. */
function DateForBatch({ count, onCancel, onAdd }: { count: number; onCancel: () => void; onAdd: (date: string) => void }) {
  const [date, setDate] = useState("");
  return (
    <Panel title="Effective date for these files" outlined>
      <Alert severity="info">{`This collection needs each file’s first day in force. The date applies to the ${String(count)} chosen file${count === 1 ? "" : "s"}.`}</Alert>
      <Box sx={{ display: "flex", gap: 1.5, alignItems: "center", flexWrap: "wrap" }}>
        <TextField type="date" size="small" label="Effective from" required value={date} onChange={(e) => { setDate(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
        <Button variant="contained" disabled={!date} onClick={() => { onAdd(date); }}>Add files</Button>
        <Button color="inherit" onClick={onCancel}>Cancel</Button>
      </Box>
    </Panel>
  );
}

export default function CollectionPage() {
  const { id = "" } = useParams();
  const { pathname } = useLocation();
  const tab = TABS.find((t) => pathname.endsWith(`/${t}`)) ?? "overview";
  const q = useQuery({
    queryKey: collectionKeys.detail(id),
    queryFn: () => getCollection(id),
    refetchInterval: (query) => (query.state.data && anyProcessing(query.state.data) ? PROCESSING_POLL_MS : false),
  });
  const readQuality = useQuery({ queryKey: readQualityKeys.collections, queryFn: listReadQuality, enabled: isLive("/collection/:id/quality") });
  const uploads = useCollectionUploads();
  const [waiting, setWaiting] = useState<File[]>([]);
  const base = `/collection/${encodeURIComponent(id)}`;
  return (
    <Section>
      <Crumbs items={[{ label: "Knowledge", to: "/knowledge/collections" }, { label: "Collections", to: "/knowledge/collections" }]} />
      <Loadable query={q}>
        {(c) => (
          <>
            <PageHeader
              title={c.name}
              subtitle={c.description || undefined}
              actions={(
                <FilePickButton
                  label="Upload files"
                  disabled={uploads.busy || waiting.length > 0}
                  onFiles={(files) => { if (c.effectiveFrom === PER_FILE_DATE) setWaiting(files); else void uploads.run(c.id, files); }}
                />
              )}
            />
            {waiting.length ? (
              <DateForBatch
                count={waiting.length}
                onCancel={() => { setWaiting([]); }}
                onAdd={(date) => { const files = waiting; setWaiting([]); void uploads.run(c.id, files.map((file) => ({ file, effectiveFrom: date }))); }}
              />
            ) : null}
            {uploads.items.length ? <Panel title="Adding files" outlined><UploadList items={uploads.items} /></Panel> : null}
            <PageTabs tabs={[
              { label: "Overview", to: `${base}/overview` },
              { label: "Documents", to: `${base}/documents`, badge: String(c.documents.length) },
              ...(readQuality.isSuccess ? [qualityTab(base, readQuality.data.items.find((x) => x.collection_id === c.id)?.to_check ?? 0)] : []),
            ]} />
            {tab === "overview" ? <Overview c={c} /> : tab === "documents" ? <Documents c={c} /> : <CollectionReadQuality collectionId={c.id} />}
          </>
        )}
      </Loadable>
    </Section>
  );
}
