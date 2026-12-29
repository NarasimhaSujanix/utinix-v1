// Models & GPUs › GPU serving (/models/serving): GPU pools you own, each with a sized profile and a
// warm standby. View only: the infrastructure team scales, drains and restarts pools on the servers.
// A row opens the pool. Data: models.getServing, models.getPool.
import Box from "@mui/material/Box";
import LinearProgress from "@mui/material/LinearProgress";
import { useState } from "react";
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import { BarChart, Columns, IconBox, Loadable, PageHeader, Panel, RowTable, Section, SidePanel, StatGrid, StatusChip, Text, ViewOnly } from "../../components";

const Use = ({ pct, label }: { pct: number; label: string }) => (
  <Box sx={{ display: "flex", alignItems: "center", gap: 1, flex: 1 }}>
    <LinearProgress variant="determinate" value={pct} color={pct > 85 ? "error" : "success"} sx={{ flex: 1, height: 6, borderRadius: 3 }} aria-label={label} />
    <Box component="span" sx={{ fontSize: 12, minWidth: 32 }}>{pct}%</Box>
  </Box>
);

function PoolPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getPool, { poolId: id });
  const p = q.data?.pool;
  return (
    <SidePanel
      open
      onClose={onClose}
      title={p?.name ?? "Pool"}
      sub={p ? `${p.hardware} · profile ${p.profile}` : ""}
      icon={<IconBox icon="server" tone="ok" />}
    >
      <Loadable query={q}>
        {({ pool, gpus, busy, note }) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={pool.health} /><Text muted>{pool.serving}</Text></Box>
            <Columns cols={3}>
              {[["GPU use", `${String(pool.gpuUse)}%`], ["Queue", String(pool.queue)], ["Tokens/s", pool.tokensPerSecond.toLocaleString("en-IN")]].map(([l, v]) => (
                <Panel key={l} outlined><Box sx={{ fontSize: 12, color: "text.secondary" }}>{l}</Box><Box sx={{ fontSize: 20, fontWeight: 700 }}>{v}</Box></Panel>
              ))}
            </Columns>
            <Text bold>GPUs</Text>
            {gpus.map((g) => <Box key={g.id} sx={{ display: "flex", gap: 1, alignItems: "center" }}><code style={{ width: 60 }}>{g.id}</code><Use pct={g.use} label={g.id} /></Box>)}
            <Text bold>Busy hours, last 7 days</Text>
            <BarChart series={busy} />
            <Text muted>{note}</Text>
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

export default function ModelsServingPage() {
  const q = useApiQuery(api.getServing);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader title="GPU serving" subtitle="Models run on GPU servers you own. Each pool has a sized profile and a warm standby." />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <ViewOnly>View only. Pools are scaled, drained and restarted by your infrastructure team on the servers.</ViewOnly>
            <RowTable
              rows={d.pools}
              onRowClick={(p) => { setOpen(p.id); }}
              rowLabel={(p) => `Open ${p.name}`}
              columns={[
                { label: "Pool", width: "12%", render: (p) => <Box><b style={{ fontSize: 13 }}>{p.name}</b>{p.note ? <Box sx={{ fontSize: 12, color: "text.secondary" }}>{p.note}</Box> : null}</Box> },
                { label: "Hardware", width: "16%", render: (p) => <Text>{p.hardware}</Text> },
                { label: "Serving", width: "22%", render: (p) => <Text>{p.serving}</Text> },
                { label: "GPU use", width: "18%", render: (p) => <Use pct={p.gpuUse} label={`${p.name} GPU use`} /> },
                { label: "Memory", width: "8%", align: "right", render: (p) => `${String(p.memory)}%` },
                { label: "Queue", width: "7%", align: "right", render: (p) => p.queue },
                { label: "Profile", width: "7%", render: (p) => <StatusChip label={p.profile} tone="mut" /> },
                { label: "Health", width: "10%", render: (p) => <StatusChip label={p.health} /> },
              ]}
            />
          </>
        )}
      </Loadable>
      {open ? <PoolPanel id={open} onClose={() => { setOpen(null); }} /> : null}
    </Section>
  );
}
