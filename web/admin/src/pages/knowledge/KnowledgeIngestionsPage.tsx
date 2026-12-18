// Knowledge › Add documents (/knowledge/ingestions). Live: POST /admin/v1/ingestions and
// GET /admin/v1/ingestions/{job_id}. Needs knowledge_owner or platform_admin; identity comes
// from the session cookie only (I-2), so the form never sends who is asking.
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useSearchParams } from "react-router";
import { createIngestion, getIngestion, isSettled, type IngestionRequest } from "../../api/live/ingestions";
import { Columns, KeyValues, LoadError, Loading, PageHeader, Panel, Section, StatusChip, Text } from "../../components";
import { failureText, stateLabel } from "./IngestionLabels";

const EMPTY = { collection_id: "", object_ref: "", filename: "", doc_family_id: "", effective_from: "", effective_to: "" };
type Draft = typeof EMPTY;
const LABELS: Record<keyof Draft, string> = {
  collection_id: "Collection id",
  object_ref: "Stored object id",
  filename: "File name (optional)",
  doc_family_id: "Replaces document (optional)",
  effective_from: "In force from (optional)",
  effective_to: "In force until (optional)",
};

/** Empty optional fields are left out rather than sent as "". */
function toRequest(d: Draft): IngestionRequest {
  const opt = (v: string) => (v.trim() === "" ? null : v.trim());
  return {
    collection_id: d.collection_id.trim(),
    object_ref: d.object_ref.trim(),
    filename: opt(d.filename),
    doc_family_id: opt(d.doc_family_id),
    effective_from: opt(d.effective_from),
    effective_to: opt(d.effective_to),
  };
}

function JobStatus({ jobId }: { jobId: string }) {
  const job = useQuery({
    queryKey: ["ingestions.job", jobId],
    queryFn: () => getIngestion(jobId),
    refetchInterval: (q) => (q.state.data && isSettled(q.state.data.state) ? false : 2000),
  });
  if (job.isPending) return <Loading />;
  if (job.isError) return <LoadError error={job.error} />;
  const j = job.data;
  return (
    <Box aria-live="polite">
      <KeyValues items={[{ label: "Job", value: j.job_id }, { label: "Collection", value: j.collection_id }, { label: "Passages stored", value: String(j.chunk_count) }]} />
      <Box sx={{ mt: 1.5 }}><StatusChip label={stateLabel[j.state].label} tone={stateLabel[j.state].tone} /></Box>
      {j.failures.map((f, i) => <Text key={i} muted>{`${failureText(f)}${f.detail_code ? ` (${f.detail_code})` : ""}`}</Text>)}
    </Box>
  );
}

export default function KnowledgeIngestionsPage() {
  const [params, setParams] = useSearchParams();
  const jobId = params.get("job") ?? "";
  const [draft, setDraft] = useState<Draft>(EMPTY);
  // One key per draft: resending the same draft is a no-op on the server, a changed one is new.
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [lookup, setLookup] = useState(jobId);
  const send = useMutation({
    mutationFn: (d: Draft) => createIngestion(toRequest(d), key),
    onSuccess: (r) => {
      setDraft(EMPTY);
      setKey(crypto.randomUUID());
      setLookup(r.job_id);
      setParams({ job: r.job_id });
    },
  });

  const edit = (field: keyof Draft, value: string) => {
    setDraft((d) => ({ ...d, [field]: value }));
    setKey(crypto.randomUUID());
  };
  const submit = (e: SyntheticEvent) => { e.preventDefault(); send.mutate(draft); };
  const check = (e: SyntheticEvent) => { e.preventDefault(); if (lookup.trim()) setParams({ job: lookup.trim() }); };

  return (
    <Section>
      <PageHeader
        title="Add documents"
        subtitle="Queue a stored file for reading into a collection. Who can find it comes from the collection; you never set it here."
      />
      <Columns cols={2}>
        <Panel title="Queue a document">
          <Box component="form" onSubmit={submit} sx={{ display: "grid", gap: 1.5 }}>
            <Alert severity="info">
              Uploading from the browser is not available yet. Store the file with <code>utinix lens add</code> and paste the object id it prints.
            </Alert>
            {(Object.keys(EMPTY) as (keyof Draft)[]).map((field) => (
              <TextField
                key={field}
                size="small"
                label={LABELS[field]}
                value={draft[field]}
                required={field === "collection_id" || field === "object_ref"}
                type={field.startsWith("effective") ? "date" : "text"}
                slotProps={field.startsWith("effective") ? { inputLabel: { shrink: true } } : {}}
                onChange={(e) => { edit(field, e.target.value); }}
              />
            ))}
            {send.isError ? <LoadError error={send.error} /> : null}
            <Box><Button type="submit" variant="contained" loading={send.isPending}>Queue document</Button></Box>
          </Box>
        </Panel>
        <Panel title="Job progress">
          <Box component="form" onSubmit={check} sx={{ display: "flex", gap: 1, mb: 2 }}>
            <TextField size="small" label="Job id" value={lookup} onChange={(e) => { setLookup(e.target.value); }} sx={{ flex: 1 }} />
            {/* inherit: the brand red outline fails 4.5:1 in dark mode (axe) */}
            <Button type="submit" variant="outlined" color="inherit">Check</Button>
          </Box>
          {jobId ? <JobStatus jobId={jobId} /> : <Text muted>Queue a document, or enter a job id, to follow its progress.</Text>}
        </Panel>
      </Columns>
    </Section>
  );
}
