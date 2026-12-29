// Users & access › Document permissions (/access/documents).
// Which groups can search each collection, by collection or by group, filtered by department.
// A collection opens a side panel to set its template, all staff, groups and (confidential
// collections only) named people; a group opens the group panel.
// Data: access.getDocumentPermissions, access.updateCollectionAccess, access.syncPermissions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { CollectionAccess, DocumentPermissionsView } from "../../api/types/access";
import type { Column } from "../../components";
import {
  Callout,
  Icon,
  IconBox,
  Loadable,
  PageHeader,
  RowTable,
  Section,
  SegmentFilter,
  SidePanel,
  StatGrid,
  StatusChip,
  Text,
} from "../../components";
import { CollectionAccessEditor } from "./CollectionAccessEditor";
import { GroupPanel } from "./GroupPanel";

const ALL = "All departments";
const CONF = "Confidential files";
const n = (v: number) => v.toLocaleString("en-IN");
type GroupRow = DocumentPermissionsView["groups"][number];

/** All staff, or how many groups (and named people) from which departments. */
function Who({ c }: { c: CollectionAccess }) {
  if (c.allStaff) return <StatusChip label="All staff" tone="ok" />;
  const d = c.departments;
  return (
    <Box>
      <Text>{c.groups.length} group{c.groups.length === 1 ? "" : "s"}{c.named.length ? ` + ${String(c.named.length)} named` : ""}</Text>
      <Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{d.slice(0, 3).join(", ")}{d.length > 3 ? ` +${String(d.length - 3)} more` : ""}</Box>
    </Box>
  );
}

function CollectionPanel({ c, view, onClose }: { c: CollectionAccess; view: DocumentPermissionsView; onClose: () => void }) {
  return (
    <SidePanel open onClose={onClose} title={c.name} sub={`${n(c.documents)} documents · owner ${c.owner} · ${c.rulesFrom}`} icon={<IconBox icon="lock" />} footer={<Button onClick={onClose}>Close</Button>}>
      <CollectionAccessEditor c={c} view={view} onSaved={onClose} />
    </SidePanel>
  );
}

export default function AccessDocumentsPage() {
  const q = useApiQuery(api.getDocumentPermissions);
  const sync = useApiSend(api.syncPermissions);
  const [mode, setMode] = useState("By collection");
  const [dept, setDept] = useState(ALL);
  const [open, setOpen] = useState<string | null>(null);
  const [group, setGroup] = useState<string | null>(null);

  const colColumns: Column<CollectionAccess>[] = [
    { label: "Collection", width: "24%", render: (c) => <Box><b>{c.name}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>Owner: {c.owner}</Box></Box> },
    { label: "Who can search it", width: "22%", render: (c) => <Who c={c} /> },
    { label: "People", width: "9%", align: "right", render: (c) => n(c.people) },
    { label: "Template", width: "15%", render: (c) => (c.confidential ? <StatusChip label={CONF} tone="warn" /> : <Text>{c.template}</Text>) },
    { label: "Rules also come from", width: "18%", render: (c) => <Text>{c.rulesFrom}</Text> },
    { label: "Last sync", width: "12%", render: (c) => <Text>{c.lastSync}</Text> },
  ];
  const groupColumns = (total: number): Column<GroupRow>[] => [
    { label: "Group", width: "20%", render: (g) => <b>{g.name}</b> },
    { label: "Department", width: "15%", render: (g) => <Text>{g.department}</Text> },
    { label: "Members", width: "9%", align: "right", render: (g) => n(g.members) },
    { label: "Can search", width: "42%", render: (g) => <Box><Text>{g.canSearch.length} of {total}</Text><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{g.canSearch.join(", ") || "Nothing"}</Box></Box> },
    { label: "Template", width: "14%", render: (g) => <Text>{g.template}</Text> },
  ];

  return (
    <Section>
      <PageHeader
        title="Document permissions"
        subtitle="Which groups can search each collection. Utinix also keeps each file’s own permissions from its source, and checks both inside the search itself."
        actions={<Button startIcon={<Icon name="retry" fontSize="small" />} loading={sync.pending} onClick={() => { sync.send({}, { done: () => "Permission sync started for all collections" }); }}>Sync from sources</Button>}
      />
      <Loadable query={q}>
        {(v) => {
          const dGroups = dept === ALL ? null : new Set(v.groups.filter((g) => g.department === dept).map((g) => g.name));
          const cols = v.collections.filter((c) => !dGroups || c.owner === dept || c.allStaff || c.groups.some((g) => dGroups.has(g)));
          const gs = v.groups.filter((g) => !dGroups || dGroups.has(g.name));
          const depts = [ALL, ...new Set(v.groups.map((g) => g.department))];
          const panel = open ? v.collections.find((c) => c.id === open) : undefined;
          return (
            <>
              <StatGrid
                stats={[
                  { label: "Documents with access rules", value: n(v.stats.documentsWithRules), tone: "pri", icon: "lock" },
                  { label: "Last sync from sources", value: v.stats.lastSync, tone: "sec", icon: "retry" },
                  { label: "Permission leaks in tests", value: String(v.stats.leaks), tone: "ok", icon: "shield" },
                  { label: "Confidential collections", value: String(v.stats.confidential), tone: "warn", icon: "eye" },
                ]}
              />
              <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5 }}>
                <SegmentFilter label="View" options={["By collection", "By group"]} value={mode} onChange={setMode} />
                <TextField select size="small" value={dept} onChange={(e) => { setDept(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Department" } }} sx={{ minWidth: 200 }}>
                  {depts.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}
                </TextField>
                <Typography sx={{ fontSize: 12, color: "text.secondary" }}>{mode === "By group" ? "Click a group to change what it can search." : "Click a collection to choose its groups."}</Typography>
              </Box>
              {mode === "By collection" ? (
                <RowTable rows={cols} columns={colColumns} onRowClick={(c) => { setOpen(c.id); }} rowLabel={(c) => `Open ${c.name}`} empty="No collection is visible to this department." />
              ) : (
                <RowTable rows={gs} columns={groupColumns(v.collections.length)} onRowClick={(g) => { setGroup(g.id); }} rowLabel={(g) => `Open ${g.name}`} />
              )}
              <Callout>
                A person finds a document only if one of their groups can search the collection <b>and</b> the file’s own permissions in the source (SharePoint, file share, e-Office) allow them. Confidential collections are never open to all staff.
              </Callout>
              {panel ? <CollectionPanel key={panel.id} c={panel} view={v} onClose={() => { setOpen(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
      {group ? <GroupPanel groupId={group} onClose={() => { setGroup(null); }} /> : null}
    </Section>
  );
}
