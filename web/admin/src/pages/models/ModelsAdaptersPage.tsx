// Models & GPUs › Customisation (/models/adapters): small adapters trained on your own examples, only
// where tests show a gap, each with where its training data came from, how it was tested and where it
// is used. View only: the ML team prepares and runs training jobs. Data: models.listAdapters.
import Box from "@mui/material/Box";
import LinearProgress from "@mui/material/LinearProgress";
import { useState } from "react";
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import type { AdapterRow, AdapterSource } from "../../api/types/models";
import { Callout, Columns, Heading, Icon, IconBox, KeyValues, Loadable, PageHeader, Panel, RowTable, Section, SidePanel, StatGrid, StatusChip, Text, ViewOnly } from "../../components";

const n = (x: number) => x.toLocaleString("en-IN");

const STEPS: [string, string, string][] = [
  ["alert", "A test shows a gap", "A Proof run shows an assistant falling short on style, format or recognition"],
  ["db", "Data is chosen", "Examples from one of five sources, approved by the data owner"],
  ["shield", "Data is cleaned", "Personal data masked, duplicates removed, a share held back for testing"],
  ["server", "Trained on your GPUs", "One GPU, off-peak, inside your data centre"],
  ["check", "Tested, then used", "Compared on held-back examples; approved adapters are switched on for named assistants"],
];

const SourceCell = ({ src, note }: { src: AdapterSource | undefined; note: string }) => (
  <Box sx={{ display: "flex", gap: 1, alignItems: "flex-start" }}>
    <Icon name={src?.icon ?? "db"} fontSize="small" />
    <Box><b style={{ fontSize: 13 }}>{src?.name}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{note}</Box></Box>
  </Box>
);

/** Before and after on held-back examples: the line marks the base model, the bar is with the adapter. */
function BeforeAfter({ label, before, after }: { label: string; before: number; after: number }) {
  const worse = after < before;
  return (
    <Box>
      <Box sx={{ display: "flex", gap: 1, fontSize: 13 }}>
        <Box sx={{ flex: 1 }}>{label}</Box>
        <Box sx={{ color: "text.secondary" }}>{before}%</Box>→<Box component="b" sx={{ color: after > before ? "success.main" : worse ? "error.main" : "inherit" }}>{after}%</Box>
      </Box>
      <Box sx={{ position: "relative" }}>
        <LinearProgress variant="determinate" value={after} color={worse ? "error" : "success"} sx={{ height: 6, borderRadius: 3 }} aria-label={`${label} with the adapter`} />
        <Box title={`Before: ${String(before)}%`} sx={{ position: "absolute", left: `${String(before)}%`, top: -3, bottom: -3, width: 2, bgcolor: "text.primary" }} />
      </Box>
    </Box>
  );
}

function AdapterPanel({ a, src, onClose }: { a: AdapterRow; src: AdapterSource | undefined; onClose: () => void }) {
  return (
    <SidePanel open onClose={onClose} title={a.name} sub={`${a.task} · ${a.base}`} icon={<IconBox icon="sparkle" tone="pri" />}>
      <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={a.status} /><Text muted>{a.date} · owner {a.owner}</Text></Box>
      <Text bold>Why it was made</Text>
      <KeyValues items={[{ label: "Assistant", value: a.gap.assistant }, { label: "Gap found", value: a.gap.finding }]} />
      <Text bold>Training data</Text>
      <Panel outlined><SourceCell src={src} note={a.where} /></Panel>
      <KeyValues items={[
        { label: "Examples found", value: n(a.found) }, { label: "Personal data", value: a.masked }, { label: "Removed", value: a.removed },
        { label: "Used", value: <><b>{n(a.kept)}</b> examples</> },
        { label: "Split", value: `${n(a.split.train)} to train · ${n(a.split.tune)} to tune · ${n(a.split.heldBack)} held back for testing` },
        { label: "Data approved by", value: a.dataApproved },
      ]} />
      <Text bold>Training run</Text>
      <KeyValues items={[{ label: "Where", value: a.run.where }, { label: "Started", value: a.run.started }, { label: "Took", value: `${a.run.took} · ${a.run.when}` }, { label: "Stays on", value: "Your servers only" }]} />
      <Text bold>Result on {n(a.split.heldBack)} held-back examples</Text>
      <Text muted>The line marks the base model; the bar is with the adapter.</Text>
      {a.results.map((r) => <BeforeAfter key={r.label} {...r} />)}
      {a.rejectedWhy ? <Callout><b>Why it was rejected:</b> {a.rejectedWhy}</Callout> : null}
      <Text bold>Used by</Text>
      {a.usedBy.length ? a.usedBy.map((u) => <Box key={u.name} sx={{ display: "flex", gap: 1, alignItems: "center" }}><Icon name="sparkle" fontSize="small" /><Text>{u.name}</Text><Box sx={{ flex: 1 }} /><Text muted>{u.how}</Text></Box>) : <Text muted>{a.usedNext ? `Will be used by ${a.usedNext}` : "Not used"}</Text>}
      <Text bold>Record</Text>
      <KeyValues items={[{ label: "Approved by", value: a.approvers.length ? a.approvers.join(" and ") : "—" }, { label: "Checksum", value: <code style={{ fontSize: 12 }}>{a.checksum ? `sha256:${a.checksum}` : "—"}</code> }, { label: "Stored", value: "Model register · India" }]} />
    </SidePanel>
  );
}

export default function ModelsAdaptersPage() {
  const q = useApiQuery(api.listAdapters);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader title="Customisation" subtitle="Small adapters trained on your own examples, only where tests show a gap. Each one is listed with where its training data came from, how it was tested and where it is used." />
      <Loadable query={q}>
        {(d) => {
          const src = (id: string) => d.sources.find((s) => s.id === id);
          const sel = d.items.find((a) => a.id === open);
          return (
            <>
              <StatGrid stats={d.stats} />
              <ViewOnly>View only. Training jobs are prepared and run by your ML team. Each job needs a test result showing a gap and the data owner’s approval, and every step is recorded here.</ViewOnly>
              <Panel title="How an adapter is made" outlined>
                <Columns cols={5}>
                  {STEPS.map(([icon, title, note], i) => (
                    <Box key={title} sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
                      <Box sx={{ display: "flex", gap: 0.75, alignItems: "center" }}><StatusChip label={String(i + 1)} tone="pri" /><Icon name={icon} fontSize="small" /></Box>
                      <b style={{ fontSize: 13 }}>{title}</b>
                      <Box sx={{ fontSize: 12, color: "text.secondary" }}>{note}</Box>
                    </Box>
                  ))}
                </Columns>
              </Panel>
              <Heading>Adapters</Heading>
              <RowTable
                rows={d.items}
                onRowClick={(a) => { setOpen(a.id); }}
                rowLabel={(a) => `Open ${a.name}`}
                columns={[
                  { label: "Adapter", width: "20%", render: (a) => <Box><b style={{ fontSize: 13 }}>{a.name}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{a.date} · {a.owner}</Box></Box> },
                  { label: "Task", width: "9%", render: (a) => <StatusChip label={a.task} tone="mut" /> },
                  { label: "Base model", width: "10%", render: (a) => <Text>{a.base}</Text> },
                  { label: "Training data", width: "25%", render: (a) => <SourceCell src={src(a.source)} note={`${n(a.kept)} examples after cleaning`} /> },
                  { label: "Result on held-back examples", width: "16%", render: (a) => { const r = a.results[0]; return r ? <Text>{r.label}: {r.before}% → <b>{r.after}%</b></Text> : null; } },
                  { label: "Used by", width: "12%", render: (a) => a.usedBy.length ? <Text>{a.usedBy.map((u) => u.name).join(", ")}</Text> : <Text muted>{a.usedNext ? "Not yet" : "None"}</Text> },
                  { label: "Status", width: "8%", render: (a) => <StatusChip label={a.status} /> },
                ]}
              />
              <Heading>Training jobs</Heading>
              <RowTable
                rows={d.jobs}
                columns={[
                  { label: "Job", width: "24%", render: (j) => <Box><b style={{ fontSize: 13 }}>{j.name}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{j.owner}</Box></Box> },
                  { label: "Base model", width: "11%", render: (j) => <Text>{j.base}</Text> },
                  { label: "Training data", width: "33%", render: (j) => <SourceCell src={src(j.source)} note={j.data} /> },
                  { label: "Progress", width: "18%", render: (j) => <Box><LinearProgress variant="determinate" value={j.progress} sx={{ height: 6, borderRadius: 3 }} aria-label={`${j.name} progress`} /><Box sx={{ fontSize: 12, color: "text.secondary", mt: 0.5 }}>{j.progress ? `${String(j.progress)}% · ` : ""}{j.when}</Box></Box> },
                  { label: "Status", width: "14%", render: (j) => <StatusChip label={j.status} /> },
                ]}
              />
              <Heading>Where training data comes from</Heading>
              <RowTable
                rows={d.sources}
                columns={[
                  { label: "Source", width: "22%", render: (s) => <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><Icon name={s.icon} fontSize="small" /><b style={{ fontSize: 13 }}>{s.name}</b></Box> },
                  { label: "What is used", width: "52%", render: (s) => <Text>{s.what}</Text> },
                  { label: "Good for", width: "26%", render: (s) => <Text>{s.goodFor}</Text> },
                ]}
              />
              <Callout><b>When not to train:</b> if the answer lives in a document, it belongs in a knowledge collection so answers keep their citations. Adapters are for style, formats and recognition, such as meter photos. Only sources the job owner may read can be used, and confidential collections need their owner’s approval.</Callout>
              {sel ? <AdapterPanel a={sel} src={src(sel.source)} onClose={() => { setOpen(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
