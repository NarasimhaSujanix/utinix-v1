// Knowledge › Collections (/knowledge/collections).
// How documents get in (four steps), the figures, and every collection. A row opens it.
// Data: knowledge.listCollections.
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { CollectionRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import { Columns, Icon, Loadable, NavButton, PageHeader, Panel, PersonAvatar, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";
import { SRC } from "./collectionParts";

const STEPS = [
  ["plug", "1 · Connect or upload", "SharePoint, Google Drive, file shares, e-Office, web pages – or upload files."],
  ["file", "2 · Read", "Lens reads text, scans and tables, and labels each section."],
  ["shield", "3 · Check", "Malware scan, personal data, duplicates and versions."],
  ["search", "4 · Index with permissions", "Searchable only by people allowed to open the original."],
];

const columns: Column<CollectionRow>[] = [
  { label: "Collection", width: "24%", render: (c) => <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}><b>{c.name}</b>{c.sensitivity !== "Internal" ? <StatusChip label={c.sensitivity} tone="err" /> : null}</Box> },
  { label: "Department", width: "11%", render: (c) => c.department },
  { label: "Owner", width: "14%", render: (c) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={c.owner} size={24} />{c.owner}</Box> },
  { label: "Docs", width: "7%", align: "right", render: (c) => c.docs.toLocaleString("en-IN") },
  { label: "Source", width: "20%", render: (c) => <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, fontSize: 13 }}><Icon name={SRC[c.source.kind][0]} fontSize="small" /><span>{c.source.name}</span>{c.moreSources ? <StatusChip label={`+${String(c.moreSources)}`} tone="mut" /> : null}</Box> },
  { label: "Refresh", width: "12%", render: (c) => <Text>{c.refresh}</Text> },
  { label: "Status", width: "12%", render: (c) => (c.reading ? <Box sx={{ display: "flex", gap: 0.75, alignItems: "center" }}><CircularProgress size={12} /><StatusChip label="First read" tone="warn" /></Box> : <StatusChip label={`Synced ${c.lastSync}`} tone="ok" />) },
];

export default function KnowledgeCollectionsPage() {
  const q = useApiQuery(api.listCollections, undefined, undefined, { poll: [900, (v) => v.items.some((c) => c.reading)] });
  const navigate = useNavigate();
  return (
    <Section>
      <PageHeader title="Collections" subtitle="Your organisation’s memory, one collection per department. Each has an owner, one or more sources and a refresh schedule." actions={<NavButton to="/knowledge/new" label="New collection" icon="plus" variant="primary" />} />
      <Columns cols={4}>
        {STEPS.map(([icon = "", t, d]) => <Panel key={t} outlined><Icon name={icon} /><b style={{ fontSize: 13 }}>{t}</b><Text muted>{d}</Text></Panel>)}
      </Columns>
      <Loadable query={q}>
        {(v) => <><StatGrid stats={v.stats} /><RowTable rows={v.items} columns={columns} onRowClick={(c) => { void navigate(`/collection/${c.id}`); }} rowLabel={(c) => `Open ${c.name}`} /></>}
      </Loadable>
    </Section>
  );
}
