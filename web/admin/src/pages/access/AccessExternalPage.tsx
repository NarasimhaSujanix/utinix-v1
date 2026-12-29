// Users & access › External activity (/access/external).
// Today's vendor and consumer figures, flagged events (view the masked conversation in a side
// panel; report or close), vendor activity and what consumers ask about.
// Data: access.getExternalActivity and the flag actions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Typography from "@mui/material/Typography";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ExternalFlag, ExternalView } from "../../api/types/access";
import type { Column } from "../../components";
import { Breakdown, Icon, IconBox, KeyValues, Loadable, Meter, PageHeader, RowTable, Section, SidePanel, StatGrid, StatusChip, Text } from "../../components";

const H2 = ({ children }: { children: ReactNode }) => <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600 }}>{children}</Typography>;
const H3 = ({ children }: { children: ReactNode }) => <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>{children}</Typography>;

function FlagPanel({ f, onClose }: { f: ExternalFlag; onClose: () => void }) {
  const close = useApiSend(api.closeExternalFlag);
  const report = useApiSend(api.reportExternalFlag);
  const p = { params: { flagId: f.id } };
  return (
    <SidePanel
      open
      onClose={onClose}
      title={f.id}
      sub={`${f.channel} · ${f.who}`}
      icon={<IconBox icon="alert" tone="warn" />}
      footer={
        <>
          <Button onClick={() => { report.send({}, { ...p, done: (r) => r.message }); }}>Report</Button>
          <Box sx={{ flex: 1 }} />
          <Button variant="contained" loading={close.pending} onClick={() => { close.send({}, { ...p, done: (r) => r.message, then: onClose }); }}>Close</Button>
        </>
      }
    >
      <Box><StatusChip label={f.action} tone="err" /></Box>
      <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>Conversation (masked)</Typography>
      {f.conversation.map((m, i) => (
        <Card key={i} variant="outlined" sx={{ px: 1.5, py: 1.25, display: "flex", flexDirection: "column", gap: 0.25, bgcolor: m.from === "System" ? "action.hover" : undefined }}>
          <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{m.from}</Box>
          <Box component="span" sx={{ fontSize: 13 }}>{m.text}</Box>
        </Card>
      ))}
    </SidePanel>
  );
}

function Body({ v }: { v: ExternalView }) {
  const navigate = useNavigate();
  const close = useApiSend(api.closeExternalFlag);
  const [open, setOpen] = useState<string | null>(null);
  const flag = v.flagged.find((f) => f.id === open);
  const flagCols: Column<ExternalFlag>[] = [
    { label: "Ref", width: "10%", render: (f) => <Box component="code" sx={{ fontSize: 12, whiteSpace: "nowrap" }}>{f.id}</Box> },
    { label: "Channel", width: "14%", render: (f) => <Text>{f.channel}</Text> },
    { label: "What happened", width: "34%", render: (f) => <Text>{f.what}</Text> },
    { label: "What Utinix did", width: "24%", render: (f) => <Text>{f.action}</Text> },
    {
      label: "", width: "18%", align: "right",
      render: (f) => (
        <Box sx={{ display: "flex", gap: 1, justifyContent: "flex-end" }}>
          <Button size="small" onClick={() => { setOpen(f.id); }}>View</Button>
          <Button size="small" onClick={() => { close.send({}, { params: { flagId: f.id }, done: (r) => r.message }); }}>Close</Button>
        </Box>
      ),
    },
  ];
  const vendorCols: Column<ExternalView["vendors"][number]>[] = [
    { label: "Organisation", width: "32%", render: (r) => r.name },
    { label: "People active", width: "14%", align: "right", render: (r) => r.active },
    { label: "Questions", width: "13%", align: "right", render: (r) => r.questions },
    { label: "Blocked", width: "12%", align: "right", render: (r) => r.blocked },
    { label: "Budget used", width: "29%", render: (r) => <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><Box sx={{ flex: 1 }}><Meter pct={r.budgetUsed} /></Box><Box component="span" sx={{ fontSize: 12 }}>{r.budgetUsed}%</Box></Box> },
  ];
  return (
    <>
      <H2>Today</H2>
      <StatGrid stats={v.stats} />
      <Box sx={{ display: "flex", gap: 3, alignItems: "flex-start", flexWrap: "wrap" }}>
        <Box sx={{ flex: "999 1 560px", minWidth: 0, display: "flex", flexDirection: "column", gap: 1.75 }}>
          <H2>Flagged</H2>
          <RowTable rows={v.flagged} columns={flagCols} empty="Nothing flagged." />
          <H2>Vendor activity</H2>
          <RowTable rows={v.vendors} columns={vendorCols} onRowClick={(r) => { void navigate(`/vendor/${r.id}`); }} rowLabel={(r) => `Open ${r.name}`} />
        </Box>
        <Box sx={{ flex: "1 1 300px", minWidth: 0, display: "flex", flexDirection: "column", gap: 1.75 }}>
          <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}><H3>What consumers ask about</H3><Breakdown items={v.topics} /></Card>
          <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}><H3>Consumer conversations</H3><KeyValues items={v.consumers} /></Card>
          <Card sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
            <H3>Rules that raise a flag</H3>
            {v.rules.map((r) => <Box key={r} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><Icon name="alert" fontSize="small" />{r}</Box>)}
          </Card>
        </Box>
      </Box>
      {flag ? <FlagPanel f={flag} onClose={() => { setOpen(null); }} /> : null}
    </>
  );
}

export default function AccessExternalPage() {
  const q = useApiQuery(api.getExternalActivity);
  const exp = useApiSend(api.exportExternalActivity);
  return (
    <Section>
      <PageHeader
        title="External activity"
        subtitle="What vendors and consumers are doing, and anything that looks wrong. Personal data is masked here."
        actions={<Button startIcon={<Icon name="dl" fontSize="small" />} onClick={() => { exp.send({}, { done: (r) => r.message }); }}>Export</Button>}
      />
      <Loadable query={q}>{(v) => <Body v={v} />}</Loadable>
    </Section>
  );
}
