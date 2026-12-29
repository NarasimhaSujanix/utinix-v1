// Models & GPUs › Model register (/models/catalog): every model with licence, version and checksum.
// View only: the platform team adds, approves and retires models through the change process. A row
// opens the model's review steps or approval record. Data: models.listModels, models.getModel, models.exportModelRegister.
import Box from "@mui/material/Box";
import { useState } from "react";
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Breakdown, IconBox, KeyValues, Loadable, PageHeader, RowTable, Section, SidePanel, StatGrid, StatusChip, Text, ViewOnly } from "../../components";

function ModelPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getModel, { modelId: id });
  const d = q.data;
  return (
    <SidePanel open onClose={onClose} title={d ? `${d.model.tier} ${d.model.version}` : "Model"} sub={d?.model.usedFor} icon={<IconBox icon="cpu" tone="sec" />}>
      <Loadable query={q}>
        {({ model: m, review, record, routes, benchmarks }) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={m.status} /><Text muted>{m.origin}</Text></Box>
            <KeyValues items={[
              { label: "Size", value: m.size }, { label: "Licence", value: m.licence }, { label: "Checksum", value: <code style={{ fontSize: 12 }}>sha256:{m.checksum}</code> },
              { label: "Package", value: "Signed · scanned · internal mirror" }, { label: "Runs on", value: m.servedOn },
            ]} />
            <Text bold>{review ? "Review in progress" : "Approval record"}</Text>
            {review ? review.map((r) => <Box key={r.step} sx={{ display: "flex", gap: 1, alignItems: "center" }}><Text>{r.step}</Text><Box sx={{ flex: 1 }} /><StatusChip label={r.status} /></Box>) : null}
            {record ? <KeyValues items={[{ label: "Requested by", value: record.requestedBy }, { label: "Proof run", value: record.proofRun }, { label: "Approved", value: record.approved }]} /> : null}
            <Text bold>Used by routes</Text>
            {routes.length ? routes.map((r) => <Box key={r.route} sx={{ display: "flex", gap: 1 }}><code style={{ flex: 1, fontSize: 13 }}>{r.route}</code><Text muted>{r.role}</Text></Box>) : <Text muted>Not on any route yet</Text>}
            <Text bold>Benchmarks on utility tasks</Text>
            <Breakdown items={benchmarks} />
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

export default function ModelsCatalogPage() {
  const q = useApiQuery(api.listModels);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader
        title="Model register"
        subtitle="Every model in your platform, with its licence, version, checksum and approval record."
        actions={<ActionButton ep={api.exportModelRegister} label="Export register" icon="dl" />}
      />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <ViewOnly>View only. Your platform team adds, approves and retires models through the change process. Each step is recorded here and in the audit log.</ViewOnly>
            <RowTable
              rows={d.items}
              onRowClick={(m) => { setOpen(m.id); }}
              rowLabel={(m) => `Open ${m.tier} ${m.version}`}
              columns={[
                { label: "Tier", width: "10%", render: (m) => <b style={{ fontSize: 13 }}>{m.tier}</b> },
                { label: "Used for", width: "24%", render: (m) => <Text>{m.usedFor}</Text> },
                { label: "Size", width: "13%", render: (m) => <Text>{m.size}</Text> },
                { label: "Version", width: "9%", render: (m) => <code style={{ fontSize: 13 }}>{m.version}</code> },
                { label: "Licence", width: "16%", render: (m) => <Text>{m.licence}</Text> },
                { label: "Checksum", width: "10%", render: (m) => <code style={{ fontSize: 12 }}>{m.checksum}</code> },
                { label: "Approved", width: "8%", render: (m) => m.approved },
                { label: "Status", width: "10%", render: (m) => <StatusChip label={m.status} /> },
              ]}
            />
          </>
        )}
      </Loadable>
      {open ? <ModelPanel id={open} onClose={() => { setOpen(null); }} /> : null}
    </Section>
  );
}
