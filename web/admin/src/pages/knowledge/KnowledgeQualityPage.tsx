// Knowledge › Read quality (/knowledge/quality). Live: the /admin/v1/read-quality routes. How sure
// the readers were of each file, which pages to compare with the original, and an owner's two
// answers: accept it, or have the file read again. Counts and codes only, never document text (I-1).
// One collection's part of it is also the Reading quality tab of that collection's page.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import LinearProgress from "@mui/material/LinearProgress";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import {
  acceptReading, getCollectionReadQuality, listReadQuality, readQualityKeys, rereadDocument,
  type ReadQualityCollection, type ReadQualityDocument,
} from "../../api/live/readQuality";
import type { Column } from "../../components";
import {
  Callout, DataTable, KeyValues, Loadable, PageHeader, Panel, RichCell, RowTable, Section, SidePanel, StatGrid, StatusChip, Text, useNotify,
} from "../../components";
import { failureText, isScanning, jobLabel } from "./IngestionLabels";
import { byProblem, isEarlierReading, kindLabel, problemLabel, standing, titleOf, underWay } from "./ReadQualityLabels";

const LIMIT = 500;
const ABOUT = "How sure the readers were of each file, and which pages to compare with the original. A high figure means no doubt was found; it is not a measured accuracy.";
type CollectionRow = ReadQualityCollection & { id: string };
type DocumentRow = ReadQualityDocument & { id: string };

const outOf = (clean: number, all: number) => (all === 0 ? "None" : `${String(clean)} of ${String(all)}`);
const needsCheck = (d: ReadQualityDocument) =>
  d.reading !== undefined && d.reading.concerns.length > 0 && d.reading.accepted_at === undefined;

function Quality({ value }: { value: number | undefined }) {
  if (value === undefined) return <Text muted>Not measured</Text>;
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
      <LinearProgress variant="determinate" value={value} color={value < 95 ? "warning" : "primary"} aria-label="Read quality" sx={{ flex: 1, minWidth: 48, maxWidth: 90, height: 6, borderRadius: 3 }} />
      <Box component="span" sx={{ fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>{`${String(value)}%`}</Box>
    </Box>
  );
}

function CheckChip({ document: d }: { document: ReadQualityDocument }) {
  if (d.reading === undefined) return <Text muted>—</Text>;
  if (d.reading.concerns.length === 0) return <StatusChip label="Nothing to check" tone="ok" />;
  if (d.reading.accepted_at !== undefined) return <StatusChip label="Accepted" tone="mut" />;
  return <StatusChip label="Pages to check" tone="warn" />;
}

const collectionColumns: Column<CollectionRow>[] = [
  { label: "Collection", width: "32%", render: (c) => <RichCell text={c.name} bold /> },
  { label: "Read quality", width: "24%", render: (c) => <Quality value={c.quality} /> },
  { label: "Documents", width: "14%", align: "right", render: (c) => c.documents },
  { label: "Tables read cleanly", width: "16%", align: "right", render: (c) => outOf(c.tables_clean, c.tables) },
  { label: "To check", width: "14%", align: "right", render: (c) => (c.to_check > 0 ? <StatusChip label={String(c.to_check)} tone="warn" /> : "0") },
];

const documentColumns: Column<DocumentRow>[] = [
  { label: "Document", width: "36%", render: (d) => <RichCell text={titleOf(d)} bold note={standing(d)} /> },
  { label: "Read quality", width: "22%", render: (d) => <Quality value={d.reading?.quality} /> },
  { label: "Pages", width: "10%", align: "right", render: (d) => d.reading?.pages ?? "—" },
  { label: "Latest file", width: "16%", render: (d) => <StatusChip {...jobLabel(d.job)} /> },
  { label: "Check", width: "16%", render: (d) => <CheckChip document={d} /> },
];

function DocumentPanel({ document: d, onClose }: { document: DocumentRow; onClose: () => void }) {
  const notify = useNotify();
  const client = useQueryClient();
  const refresh = () => client.invalidateQueries({ queryKey: readQualityKeys.all });
  const failed = (e: Error) => { notify(e.message, "error"); };
  const accept = useMutation({
    mutationFn: acceptReading,
    onSuccess: async () => { notify("Reading accepted"); await refresh(); },
    onError: failed,
  });
  const reread = useMutation({
    mutationFn: rereadDocument,
    // A new job stands for the document now, so this panel has nothing left to show.
    onSuccess: async () => { notify("Queued to be read again"); onClose(); await refresh(); },
    onError: failed,
  });
  const r = d.reading;
  const waiting = underWay(d.job.state) || d.job.state === "held";
  const earlier = isEarlierReading(d);
  return (
    <SidePanel
      open
      onClose={onClose}
      title={titleOf(d)}
      sub={standing(d)}
      footer={
        <>
          <Button color="inherit" disabled={waiting} loading={reread.isPending} onClick={() => { reread.mutate(d.job.job_id); }}>{earlier ? "Read latest file again" : "Read again"}</Button>
          {r && needsCheck(d) ? <Button variant="contained" loading={accept.isPending} onClick={() => { accept.mutate(r.job_id); }}>Accept reading</Button> : null}
        </>
      }
    >
      {isScanning(d.job) ? null : d.job.failures.map((f, i) => <Callout key={i} severity="error">{`Latest file: ${failureText(f)}`}</Callout>)}
      {d.job.state === "held" ? <Callout>This file is held for a decision. It cannot be read again until then.</Callout> : null}
      {earlier ? <Callout>{d.in_force ? "The figures below are of the version people search now, not of the latest file." : "The figures below are of an earlier file, not of the latest one."}</Callout> : null}
      {r === undefined ? <Text muted>{underWay(d.job.state) ? "This file is still being read." : "There is no measurement for this file. Files read before Read quality was added have none; read it again to get one."}</Text> : (
        <>
          <Quality value={r.quality} />
          <KeyValues items={[
            { label: "Kind", value: kindLabel[r.kind] },
            { label: r.pages === undefined ? "Parts read cleanly" : "Pages and pictures read cleanly", value: outOf(r.clean, r.parts) },
            { label: "Tables read cleanly", value: outOf(r.tables_clean, r.tables) },
            { label: "Scripts", value: r.scripts.map((s) => s.replaceAll("_", " ")).join(", ") || "None found" },
          ]} />
          <Box component="section" aria-label="Pages to check">
            {r.concerns.length === 0 ? <Text>The readers had no doubt about any page.</Text> : byProblem(r.concerns).map(({ problem, where }) => (
              <Box key={problem} sx={{ py: 1.25, borderTop: 1, borderColor: "divider" }}>
                <Box sx={{ display: "flex", justifyContent: "space-between", gap: 2 }}>
                  <Text bold>{problemLabel[problem].label}</Text>
                  <Box component="span" sx={{ fontVariantNumeric: "tabular-nums", textAlign: "right" }}>{where}</Box>
                </Box>
                <Text muted>{problemLabel[problem].help}</Text>
              </Box>
            ))}
          </Box>
          {needsCheck(d) ? <Text muted>Accepting takes this file off the list to check. It does not change the text people search.</Text> : null}
        </>
      )}
    </SidePanel>
  );
}

function Documents({ collection }: { collection: ReadQualityCollection }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const query = useQuery({
    queryKey: readQualityKeys.documents(collection.collection_id),
    queryFn: () => getCollectionReadQuality(collection.collection_id, LIMIT),
    // Files being read finish on their own: follow them until they have.
    refetchInterval: (q) => (q.state.data?.items.some((d) => underWay(d.job.state)) ? 3000 : false),
    select: (d) => ({ items: d.items.map((x) => ({ ...x, id: x.job.job_id })), total: d.items.length }),
  });
  const reading = query.data?.items.some((d) => underWay(d.job.state)) ?? false;
  const client = useQueryClient();
  useEffect(() => {
    // Files have just finished: the collection's totals above are out of date.
    if (!reading) void client.invalidateQueries({ queryKey: readQualityKeys.collections });
  }, [reading, client]);
  const open = query.data?.items.find((d) => d.id === openId);
  return (
    <Panel title={`Documents in ${collection.name}`}>
      <DataTable query={query} columns={documentColumns} paged onRowClick={(d) => { setOpenId(d.id); }} empty="No documents in this collection yet" />
      {query.data && query.data.total >= LIMIT && collection.documents > query.data.total ? <Text muted>{`Showing the latest ${String(query.data.total)} of ${String(collection.documents)} documents.`}</Text> : null}
      {open ? <DocumentPanel document={open} onClose={() => { setOpenId(null); }} /> : null}
    </Panel>
  );
}

/**
 * One collection's figures and documents, for the Reading quality tab of its page
 * (/collection/:id/quality). The API has no route for one collection's totals, so they are its
 * item in the list of all collections, which the Read quality page reads too.
 */
export function CollectionReadQuality({ collectionId }: { collectionId: string }) {
  const query = useQuery({ queryKey: readQualityKeys.collections, queryFn: listReadQuality });
  return (
    <Loadable query={query}>
      {({ items }) => {
        const c = items.find((x) => x.collection_id === collectionId);
        if (!c) return <Text muted>Read quality has no figures for this collection.</Text>;
        return (
          <>
            <Text muted>{ABOUT}</Text>
            <StatGrid stats={[
              { label: "Read quality", value: c.quality === undefined ? "Not measured" : `${String(c.quality)}%`, tone: "pri" },
              { label: "Pages and pictures read cleanly", value: outOf(c.clean, c.parts), tone: "ok" },
              { label: "Tables read cleanly", value: outOf(c.tables_clean, c.tables), tone: "sec" },
              { label: "Documents to check", value: String(c.to_check), tone: c.to_check > 0 ? "warn" : "ok" },
            ]} />
            <Documents collection={c} />
          </>
        );
      }}
    </Loadable>
  );
}

export default function KnowledgeQualityPage() {
  const [params, setParams] = useSearchParams();
  const query = useQuery({ queryKey: readQualityKeys.collections, queryFn: listReadQuality });
  return (
    <Section>
      <PageHeader
        title="Read quality"
        subtitle={ABOUT}
      />
      <Loadable query={query}>
        {({ items }) => {
          const chosen = items.find((c) => c.collection_id === params.get("collection")) ?? items[0];
          return (
            <>
              <RowTable
                rows={items.map((c) => ({ ...c, id: c.collection_id }))}
                columns={collectionColumns}
                onRowClick={(c) => { setParams({ collection: c.id }); }}
                empty="No collections yet"
              />
              {chosen ? <Documents key={chosen.collection_id} collection={chosen} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
