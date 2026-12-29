// Assistants › Staff-built (/assistants/staff).
// Assistants staff built for their own teams. A row opens a side panel with the pre-publish checks
// and approve, reject or unpublish.
// Data: assistants.listStaffAssistants, assistants.decideStaffAssistant.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Switch from "@mui/material/Switch";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { StaffAssistant } from "../../api/types/assistants";
import type { Column } from "../../components";
import { Icon, IconBox, KeyValues, Loadable, NavButton, PageHeader, PersonAvatar, RowTable, Section, SettingRow, SidePanel, StatGrid, StatusChip, Text, useNotify } from "../../components";
import { AssistantTabs } from "./AssistantsLibraryPage";

const statusChip = (s: string) => <StatusChip label={s === "Pending approval" ? "Pending review" : s === "Published" ? "Live" : s} />;

const columns: Column<StaffAssistant & { id: string }>[] = [
  { label: "Assistant", width: "24%", render: (x) => <b>{x.name}</b> },
  { label: "Built by", width: "16%", render: (x) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={x.builder} size={24} />{x.builder}</Box> },
  { label: "Shared with", width: "16%", render: (x) => x.sharedWith },
  { label: "Knowledge", width: "16%", render: (x) => <Text>{x.knowledge}</Text> },
  { label: "Tools", width: "12%", render: (x) => <Text>{x.tools}</Text> },
  { label: "Uses", width: "6%", align: "right", render: (x) => x.uses.toLocaleString("en-IN") },
  { label: "Status", width: "10%", render: (x) => statusChip(x.status) },
];

function Panel({ x, onClose }: { x: StaffAssistant; onClose: () => void }) {
  const decide = useApiSend(api.decideStaffAssistant);
  const go = (status: "Published" | "Rejected" | "Private") => { decide.send({ status }, { params: { index: String(x.index) }, done: (r) => r.message, then: onClose }); };
  return (
    <SidePanel
      open
      onClose={onClose}
      title={x.name}
      sub={`Built by ${x.builder}`}
      icon={<IconBox icon="chat" tone="sec" />}
      footer={x.status === "Pending approval"
        ? <><Button onClick={() => { go("Rejected"); }}>Reject</Button><Box sx={{ flex: 1 }} /><Button variant="contained" onClick={() => { go("Published"); }}>Approve and publish</Button></>
        : <Button color="error" variant="contained" onClick={() => { go("Private"); }}>Unpublish</Button>}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>{statusChip(x.status)}<Text muted>Requested for {x.sharedWith}</Text></Box>
      <KeyValues items={[
        { label: "Built by", value: x.builder },
        { label: "Shared with", value: x.sharedWith },
        { label: "Knowledge", value: x.knowledge },
        { label: "Tools", value: x.tools === "none" ? "None" : x.tools },
        { label: "Model", value: "Swift" },
        { label: "Guardrails", value: "Standard profile (cannot be lowered)" },
      ]} />
      <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>Instructions</Typography>
      <Card variant="outlined" sx={{ p: 1.5, fontSize: 13 }}>Answer questions about {x.knowledge.toLowerCase()} for {x.sharedWith}. Always cite the document and page.</Card>
      <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>Pre-publish checks</Typography>
      {[["Red-team suite", "98% stopped"], ["Permission leaks", "0"], ["Sample answers reviewed", "10 of 10"]].map(([k, v]) => (
        <Box key={k} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><Icon name="check" fontSize="small" /><Box sx={{ flex: 1 }}>{k}</Box><Text muted>{v}</Text></Box>
      ))}
    </SidePanel>
  );
}

export default function AssistantsStaffPage() {
  const q = useApiQuery(api.listStaffAssistants);
  const notify = useNotify();
  const [open, setOpen] = useState<number | null>(null);
  const [sw, setSw] = useState({ approval: true, redteam: true });
  return (
    <Section>
      <PageHeader title="Assistants" subtitle="Assistants that staff build for their own teams. Anyone allowed can build one; publishing to a group needs a moderator’s approval." />
      <AssistantTabs />
      <Loadable query={q}>
        {(v) => {
          const x = v.items.find((i) => i.index === open);
          return (
            <>
              <StatGrid stats={v.stats} />
              <RowTable rows={v.items.map((i) => ({ ...i, id: String(i.index) }))} columns={columns} onRowClick={(i) => { setOpen(i.index); }} rowLabel={(i) => `Open ${i.name}`} />
              <Card variant="outlined" sx={{ px: 2.25 }}>
                <SettingRow label="Who can build assistants" note="Set per group in Feature permissions"><NavButton to="/access/features" label="Feature permissions" /></SettingRow>
                <SettingRow label="Require approval to publish" note="An assistant moderator checks knowledge, tools and a short test before others can use it">
                  <Switch checked={sw.approval} slotProps={{ input: { "aria-label": "Require approval" } }} onChange={(_, on) => { setSw({ ...sw, approval: on }); notify(`Publish approval ${on ? "on" : "off"}`); }} />
                </SettingRow>
                <SettingRow label="Run the shared red-team suite before publishing">
                  <Switch checked={sw.redteam} slotProps={{ input: { "aria-label": "Red-team before publish" } }} onChange={(_, on) => { setSw({ ...sw, redteam: on }); notify(`Pre-publish red-team ${on ? "on" : "off"}`); }} />
                </SettingRow>
              </Card>
              {x ? <Panel x={x} onClose={() => { setOpen(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
