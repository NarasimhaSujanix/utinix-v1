// Knowledge › Quarantine (/knowledge/quarantine). Live: GET /admin/v1/ingestions/quarantine.
// Documents the first-read pipeline could not ingest. Reasons are typed codes; the list never
// carries document text, filenames or identifiers (I-1).
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { listQuarantined, type IngestionStatus } from "../../api/live/ingestions";
import type { Column } from "../../components";
import { DataTable, PageHeader, RichCell, Section, StatusChip } from "../../components";
import { failureText, stateLabel } from "./IngestionLabels";

type Row = IngestionStatus & { id: string };

const columns: Column<Row>[] = [
  // Body-coloured and underlined: the brand red fails 4.5:1 on the dark table (axe).
  { label: "Job", width: "26%", render: (r) => <Link component={RouterLink} to={`/knowledge/ingestions?job=${encodeURIComponent(r.job_id)}`} color="inherit" underline="always" sx={{ fontFamily: "ui-monospace, monospace", fontSize: 12.5 }}>{r.job_id}</Link> },
  { label: "Collection", width: "26%", render: (r) => <RichCell text={r.collection_id} code /> },
  { label: "State", width: "14%", render: (r) => <StatusChip label={stateLabel[r.state].label} tone={stateLabel[r.state].tone} /> },
  {
    label: "Why",
    width: "34%",
    render: (r) => r.failures.length === 0
      ? <RichCell note="No reason recorded" />
      : r.failures.map((f, i) => <RichCell key={i} text={failureText(f)} note={[f.detail_code, f.retryable ? "retryable" : "needs a person"].filter(Boolean).join(" · ")} />),
  },
];

const LIMITS = [50, 100, 200] as const;

export default function KnowledgeQuarantinePage() {
  const [limit, setLimit] = useState<number>(50);
  const query = useQuery({
    queryKey: ["ingestions.quarantine", limit],
    queryFn: () => listQuarantined(limit),
    select: (d) => ({ items: d.items.map((j) => ({ ...j, id: j.job_id })), total: d.items.length }),
  });
  return (
    <Section>
      <PageHeader
        title="Quarantine"
        subtitle="Documents that could not be read into a collection. Failed ones are retried on their own; quarantined ones wait for a person to fix the file and add it again."
        actions={
          <TextField select size="small" label="Show" value={limit} onChange={(e) => { setLimit(Number(e.target.value)); }} sx={{ minWidth: 120 }}>
            {LIMITS.map((n) => <MenuItem key={n} value={n}>{`Latest ${String(n)}`}</MenuItem>)}
          </TextField>
        }
      />
      <DataTable query={query} columns={columns} />
    </Section>
  );
}
