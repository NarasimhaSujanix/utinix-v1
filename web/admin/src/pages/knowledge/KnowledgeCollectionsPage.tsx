// Knowledge › Collections (/knowledge/collections). Live: GET /admin/v1/collections (AD-KN-01).
// The figures and every collection; a row opens it. Documents get in by upload for now, so the
// connector steps the mockup showed are hidden, not mocked (web/AGENTS.md).
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { collectionKeys, listCollections, type CollectionRow } from "../../api/live/collections";
import type { Column } from "../../components";
import { Icon, Loadable, NavButton, PageHeader, Panel, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";
import { SRC } from "./collectionParts";

const READING_POLL_MS = 5000;

const collectionColumns: Column<CollectionRow>[] = [
  { label: "Collection", width: "34%", render: (c) => <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}><b>{c.name}</b>{c.sensitivity && c.sensitivity !== "Internal" ? <StatusChip label={c.sensitivity} tone={c.sensitivity === "Public" ? "mut" : "err"} /> : null}</Box> },
  { label: "Owner", width: "18%", render: (c) => <Text>{c.owner || "—"}</Text> },
  { label: "Documents", width: "12%", align: "right", render: (c) => c.docs.toLocaleString("en-IN") },
  { label: "Source", width: "18%", render: (c) => <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, fontSize: 13 }}><Icon name={SRC[c.source.kind][0]} fontSize="small" /><span>{c.source.name}</span></Box> },
  { label: "Status", width: "18%", render: (c) => (c.reading ? <Box sx={{ display: "flex", gap: 0.75, alignItems: "center" }}><CircularProgress size={12} aria-hidden /><StatusChip label="Reading" tone="pri" /></Box> : c.lastSync ? <Text muted>{`Updated ${c.lastSync}`}</Text> : <Text muted>—</Text>) },
];

function NoCollections() {
  return (
    <Panel outlined>
      <b>No collections yet</b>
      <Text muted>A collection holds documents for one purpose, and only the groups you choose can find them in answers.</Text>
      <Box><NavButton to="/knowledge/new" label="Create the first collection" icon="plus" variant="primary" /></Box>
    </Panel>
  );
}

export default function KnowledgeCollectionsPage() {
  const q = useQuery({
    queryKey: collectionKeys.list,
    queryFn: listCollections,
    refetchInterval: (query) => (query.state.data?.items.some((c) => c.reading) ? READING_POLL_MS : false),
  });
  const navigate = useNavigate();
  return (
    <Section>
      <PageHeader
        title="Collections"
        subtitle="Each collection holds documents for one purpose. Only the groups chosen for it can find its documents in answers."
        actions={<NavButton to="/knowledge/new" label="New collection" icon="plus" variant="primary" />}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            {v.stats.length ? <StatGrid stats={v.stats} /> : null}
            {v.items.length
              ? <RowTable rows={v.items} columns={collectionColumns} onRowClick={(c) => { void navigate(`/collection/${encodeURIComponent(c.id)}`); }} rowLabel={(c) => `Open ${c.name}`} />
              : <NoCollections />}
          </>
        )}
      </Loadable>
    </Section>
  );
}
